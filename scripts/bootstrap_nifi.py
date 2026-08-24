import argparse
import json
import logging
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping

logger = logging.getLogger(__name__)

# Tên service trong compose, không phải localhost: NiFi gọi từ trong mạng Docker.
STORAGE_API_URL = "http://storage-api:8000"

# Tên connection mà lần chạy này đã khai, theo group. `ensure_connection` tự ghi
# vào đây và `prune_connections` xoá mọi thứ không có trong đó.
#
# Cần vì `prune_process_group` KHÔNG phủ được trường hợp này: nó chỉ xoá
# connection dính tới processor bị loại bỏ. Một connection giữa hai processor
# VẪN CÒN nhưng không còn được thiết kế khai (vd bỏ self-loop retry để chuyển
# sang retry cấp processor) thì nằm lại vĩnh viễn — flowfile vẫn chảy qua nó,
# tức là bản sửa không bao giờ có hiệu lực trên cụm đã bootstrap trước đó.
_ENSURED_CONNECTIONS: dict[str, set[str]] = {}

# Số luồng song song cho ba bước CHỜ MẠNG của flow: kiểm dataset (GET), tải
# byte nguồn (GET), ghi byte lên S3 (PUT). Mọi processor còn lại giữ 1.
#
# Đo thật trên cụm dev (40 ảnh nhỏ, nguồn S3 cùng vùng) trước khi chọn con số
# này — xem README "Luồng ingest bằng NiFi". Ở concurrency=1, thời gian mỗi
# item gần đúng bằng tổng ba round-trip mạng cộng lại vì chúng chạy nối tiếp
# tuyệt đối; đó là lý do nâng đúng ba bước này ăn gần hết phần lợi.
#
# 4 chứ không phải 16: nguồn ngoài (Hugging Face) và Viettel Cloud S3 đều là
# hệ của người khác, và host dev chỉ có 4 core thật (xem INGEST_WORKERS trong
# compose.yaml). Nâng cao hơn là đẩy tải sang phía họ để đổi lấy phần lợi
# ngày càng nhỏ.
NETWORK_BOUND_CONCURRENCY = 4

# schedulingPeriod cho mọi processor của pipeline. "0 sec" là mặc định của
# NiFi: chạy ngay khi có FlowFile trong hàng đợi.
#
# TRƯỚC ĐÂY LÀ "1 sec" VÀ ĐÓ MỚI LÀ NÚT THẮT THẬT — không phải concurrency.
# Một trigger của UpdateAttribute/EvaluateJsonPath/InvokeHTTP xử lý ĐÚNG MỘT
# FlowFile, nên chu kỳ 1 giây khoá toàn chuỗi ở 1 item/giây dù có nâng
# concurrency hay không. Đo thật: 40 ảnh mất 43 giây ở concurrency=1 và 41
# giây ở concurrency=4 — nâng song song 4 lần gần như không đổi gì, vì cả hai
# đều bị chính chu kỳ này chặn.
#
# Processor có hàng đợi rỗng KHÔNG bị trigger (mặc định @TriggerWhenEmpty tắt)
# nên "0 sec" không đốt CPU lúc rảnh.
PIPELINE_SCHEDULING_PERIOD = "0 sec"


class NifiApiConnector:
    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        max_attempts: int,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._username = username
        self._password = password
        self._max_attempts = max_attempts
        self._ssl_context = ssl._create_unverified_context()
        self._token: str | None = None

    def authenticate(self) -> None:
        body = urllib.parse.urlencode(
            {"username": self._username, "password": self._password}
        ).encode("utf-8")
        request = urllib.request.Request(
            url=f"{self._base_url}/access/token",
            data=body,
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        with urllib.request.urlopen(
            request,
            timeout=30,
            context=self._ssl_context,
        ) as response:
            token = response.read().decode("utf-8")
        if not token:
            raise RuntimeError("NiFi authentication returned an empty token")
        self._token = token

    def request(
        self,
        method: str,
        path: str,
        payload: Mapping[str, object] | None,
    ) -> dict[str, object]:
        if self._token is None:
            raise RuntimeError("NiFi API request attempted before authentication")
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        last_error: Exception | None = None
        for attempt in range(1, self._max_attempts + 1):
            request = urllib.request.Request(
                url=f"{self._base_url}{path}",
                data=body,
                method=method,
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Content-Type": "application/json",
                },
            )
            try:
                with urllib.request.urlopen(
                    request,
                    timeout=60,
                    context=self._ssl_context,
                ) as response:
                    decoded: object = json.loads(response.read())
                    return require_object(decoded, f"{method} {path}")
            except urllib.error.HTTPError as error:
                response_body = error.read().decode("utf-8", errors="replace")
                if error.code < 500 and error.code != 409:
                    raise RuntimeError(
                        "NiFi API rejected request: "
                        f"method={method}, path={path!r}, status={error.code}, "
                        f"response={response_body!r}"
                    ) from error
                last_error = RuntimeError(
                    "NiFi API transient failure: "
                    f"method={method}, path={path!r}, status={error.code}, "
                    f"response={response_body!r}"
                )
            except (TimeoutError, urllib.error.URLError) as error:
                last_error = error
            logger.warning(
                "NiFi API request failed and will be retried",
                extra={
                    "attempt": attempt,
                    "attempts": self._max_attempts,
                    "method": method,
                    "path": path,
                },
            )
            if attempt < self._max_attempts:
                time.sleep(float(min(2 ** (attempt - 1), 30)))
        if last_error is None:
            raise RuntimeError(
                f"NiFi API request exhausted retries without an error: method={method}, path={path!r}"
            )
        raise last_error


def require_object(value: object, context: str) -> dict[str, object]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise RuntimeError(f"NiFi response must be an object: context={context!r}, value={value!r}")
    return value


def require_list(value: object, context: str) -> list[object]:
    if not isinstance(value, list):
        raise RuntimeError(f"NiFi response must be a list: context={context!r}, value={value!r}")
    return value


def component_id(entity: Mapping[str, object], context: str) -> str:
    component = require_object(entity.get("component"), context)
    identifier = component.get("id")
    if not isinstance(identifier, str):
        raise RuntimeError(f"NiFi component has no ID: context={context!r}, entity={entity!r}")
    return identifier


def group_flow(api: NifiApiConnector, group_id: str) -> dict[str, object]:
    entity = api.request("GET", f"/flow/process-groups/{group_id}", None)
    process_group_flow = require_object(entity.get("processGroupFlow"), "processGroupFlow")
    return require_object(process_group_flow.get("flow"), "processGroupFlow.flow")


def ensure_process_group(
    api: NifiApiConnector,
    parent_id: str,
    name: str,
    comments: str,
    x: float,
    y: float,
) -> str:
    flow = group_flow(api, parent_id)
    for raw_group in require_list(flow.get("processGroups"), "flow.processGroups"):
        group = require_object(raw_group, "process group")
        component = require_object(group.get("component"), "process group component")
        if component.get("name") == name:
            return component_id(group, f"process group {name}")
    created = api.request(
        "POST",
        f"/process-groups/{parent_id}/process-groups",
        {
            "revision": {"version": 0},
            "component": {
                "name": name,
                "comments": comments,
                "position": {"x": x, "y": y},
            },
        },
    )
    return component_id(created, f"created process group {name}")


def disable_group_controller_services(api: NifiApiConnector, group_id: str) -> None:
    """Disable mọi controller service THUỘC group này (không phải service kế
    thừa từ group cha). NiFi từ chối xoá một process group còn service đang
    ENABLED — 409 "cannot be deleted because it is not disabled".

    Lọc theo `parentGroupId`: endpoint controller-services của một group trả
    về cả service kế thừa từ tổ tiên, disable nhầm chúng sẽ làm chết nhánh
    khác đang chạy.
    """
    response = api.request("GET", f"/flow/process-groups/{group_id}/controller-services", None)
    for raw_service in require_list(response.get("controllerServices"), "controllerServices"):
        service = require_object(raw_service, "controller service")
        component = require_object(service.get("component"), "controller service component")
        if component.get("parentGroupId") != group_id:
            continue
        if component.get("state") == "DISABLED":
            continue
        identifier = component_id(service, "controller service")
        api.request(
            "PUT",
            f"/controller-services/{identifier}/run-status",
            {
                "revision": {"version": entity_version(service, "controller service revision")},
                "state": "DISABLED",
                "disconnectedNodeAcknowledged": False,
            },
        )
        # Disable là bất đồng bộ, giống stop process group.
        for _ in range(60):
            current = api.request("GET", f"/controller-services/{identifier}", None)
            state = require_object(current.get("component"), "controller service component")
            if state.get("state") == "DISABLED":
                break
            time.sleep(1.0)
        else:
            raise RuntimeError(
                "NiFi controller service did not disable in time: "
                f"service={component.get('name')!r}, id={identifier!r}"
            )
        logger.info(
            "disabled a controller service before removing its group",
            extra={"controller_service": component.get("name")},
        )


def remove_process_group(api: NifiApiConnector, parent_id: str, name: str) -> None:
    """Xoá hẳn một process group đã bị bỏ khỏi thiết kế, nếu nó còn tồn tại.

    `prune_process_group` chỉ dọn processor BÊN TRONG một group; nó không
    biết gì về việc cả một group không còn được dùng. Không có hàm này thì
    mọi cụm NiFi đã bootstrap trước đó giữ lại group cũ vĩnh viễn — vẫn
    RUNNING, vẫn nối vào landing, vẫn tiêu tài nguyên.

    Thứ tự bắt buộc: dừng group -> xoá connection Ở GROUP CHA nối vào port
    của nó (NiFi từ chối xoá group còn connection bắc qua biên) -> xoá group.
    """
    flow = group_flow(api, parent_id)
    target: dict[str, object] | None = None
    for raw_group in require_list(flow.get("processGroups"), "flow.processGroups"):
        group = require_object(raw_group, "process group")
        component = require_object(group.get("component"), "process group component")
        if component.get("name") == name:
            target = group
            break
    if target is None:
        return
    group_id = component_id(target, f"process group {name}")
    set_process_group_state(api, group_id, "STOPPED")
    await_group_stopped(api, group_id)
    for raw_connection in require_list(
        group_flow(api, parent_id).get("connections"), "flow.connections"
    ):
        connection = require_object(raw_connection, "connection")
        component = require_object(connection.get("component"), "connection component")
        source = require_object(component.get("source"), "connection source")
        destination = require_object(component.get("destination"), "connection destination")
        if group_id not in (source.get("groupId"), destination.get("groupId")):
            continue
        identifier = component_id(connection, "connection")
        version = entity_version(connection, "connection revision")
        try:
            api.request("DELETE", f"/connections/{identifier}?version={version}", None)
        except RuntimeError as error:
            raise RuntimeError(
                "cannot delete a connection into the removed process group; empty its "
                f"queue in the NiFi UI first: group={name!r}, "
                f"connection={component.get('name')!r}, reason={error}"
            ) from error
    disable_group_controller_services(api, group_id)
    entity = api.request("GET", f"/process-groups/{group_id}", None)
    version = entity_version(entity, f"process group {name} revision")
    api.request("DELETE", f"/process-groups/{group_id}?version={version}", None)
    logger.info(
        "removed a process group that is no longer part of the flow",
        extra={"process_group": name},
    )


def detach_processor(api: NifiApiConnector, group_id: str, processor_id: str) -> None:
    """Xoá mọi connection có processor này ở một trong hai đầu.

    Cần trước khi xoá processor: NiFi trả 409 "because it is the destination of
    another component" nếu còn connection trỏ vào.
    """
    flow = group_flow(api, group_id)
    for raw_connection in require_list(flow.get("connections"), "flow.connections"):
        connection = require_object(raw_connection, "connection")
        component = require_object(connection.get("component"), "connection component")
        source = require_object(component.get("source"), "connection source")
        destination = require_object(component.get("destination"), "connection destination")
        if processor_id not in (source.get("id"), destination.get("id")):
            continue
        identifier = component_id(connection, "connection")
        revision = require_object(connection.get("revision"), "connection revision")
        version = revision.get("version")
        if not isinstance(version, int):
            raise RuntimeError(f"NiFi connection revision is invalid: connection={identifier!r}")
        api.request("DELETE", f"/connections/{identifier}?version={version}", None)


def ensure_processor(
    api: NifiApiConnector,
    group_id: str,
    name: str,
    processor_type: str,
    artifact: str,
    properties: Mapping[str, str],
    auto_terminated_relationships: list[str],
    scheduling_period: str,
    x: float,
    y: float,
    retried_relationships: list[str] | None = None,
    retry_count: int = 10,
    concurrent_tasks: int = 1,
) -> str:
    """`retried_relationships` là cơ chế retry CẤP PROCESSOR của NiFi 1.15+
    (config.retriedRelationships/retryCount, xác nhận có thật trên 2.10 bằng
    cách đọc config của một processor đang chạy qua REST API): NiFi tự chạy
    lại processor trên chính flowfile đó tối đa `retry_count` lần, penalize
    giữa các lần, rồi mới thả xuống connection của relationship như bình
    thường.

    Dùng cái này thay vì self-loop connection cho mọi retry MỚI: self-loop
    (như "commit retry" cũ) không có trần, flowfile quay vòng vĩnh viễn nếu
    lỗi là vĩnh viễn — mà mỗi vòng vẫn không báo được gì cho ingest_sources.
    Retry cấp processor có trần nên luôn kết thúc ở một relationship có
    người nhận.

    `concurrent_tasks` là số luồng NiFi chạy song song cho processor này. Mặc
    định 1 cho MỌI processor (an toàn, không giả định gì); chỉ nâng cho bước
    thật sự chờ I/O mạng và không phụ thuộc thứ tự FlowFile. Nâng bừa cho
    bước CPU-bound chỉ đổi tranh chấp này lấy tranh chấp khác."""
    retried = list(retried_relationships or [])
    flow = group_flow(api, group_id)
    for raw_processor in require_list(flow.get("processors"), "flow.processors"):
        processor = require_object(raw_processor, "processor")
        component = require_object(processor.get("component"), "processor component")
        if component.get("name") == name:
            identifier = component_id(processor, f"processor {name}")
            if component.get("type") != processor_type:
                # Kiểu processor không đổi được bằng PUT — property của kiểu mới
                # sẽ bị coi là dynamic property và processor thành Invalid. Xảy
                # ra khi bootstrap thay một processor bằng loại khác dưới cùng
                # một tên; phải xoá rồi tạo lại.
                revision = require_object(
                    processor.get("revision"), f"processor {name} revision"
                )
                version = revision.get("version")
                if not isinstance(version, int):
                    raise RuntimeError(
                        f"NiFi processor revision is invalid: processor={name!r}"
                    )
                logger.info(
                    "replacing processor because its type changed",
                    extra={
                        "processor": name,
                        "from_type": component.get("type"),
                        "to_type": processor_type,
                    },
                )
                # NiFi từ chối xoá một processor còn là hai đầu của connection
                # nào đó, nên phải gỡ connection trước. `ensure_connection` ở
                # dưới sẽ dựng lại chúng trỏ vào processor mới.
                detach_processor(api, group_id, identifier)
                api.request("DELETE", f"/processors/{identifier}?version={version}", None)
                break
            config = require_object(component.get("config"), f"processor {name} config")
            current_properties = require_object(
                config.get("properties"), f"processor {name} properties"
            )
            current_terminated = config.get("autoTerminatedRelationships")
            # Phải khớp CẢ HAI CHIỀU: mọi key trong `properties` mới đúng giá
            # trị, VÀ không còn key nào set thật trong NiFi mà `properties`
            # mới không còn khai — nếu không, xoá một property khỏi code
            # (như bỏ File Filter) sẽ không bao giờ áp dụng lên processor đã
            # tồn tại, NiFi vẫn giữ giá trị cũ vĩnh viễn. Value rỗng/None
            # nghĩa là "không set", không tính là còn set thật.
            extraneous_properties = {
                key
                for key, value in current_properties.items()
                if value not in (None, "") and key not in properties
            }
            properties_match = (
                all(current_properties.get(key) == value for key, value in properties.items())
                and not extraneous_properties
            )
            relationships_match = (
                isinstance(current_terminated, list)
                and set(current_terminated) == set(auto_terminated_relationships)
            )
            current_concurrency = config.get("concurrentlySchedulableTaskCount")
            current_retried = config.get("retriedRelationships")
            retry_match = (
                isinstance(current_retried, list)
                and set(current_retried) == set(retried)
                and config.get("retryCount") == retry_count
            )
            if (
                properties_match
                and relationships_match
                and retry_match
                and current_concurrency == concurrent_tasks
                and config.get("schedulingPeriod") == scheduling_period
            ):
                return identifier
            revision = require_object(processor.get("revision"), f"processor {name} revision")
            version = revision.get("version")
            if not isinstance(version, int):
                raise RuntimeError(f"NiFi processor revision is invalid: processor={name!r}")
            # null cho mỗi property thừa: cách chuẩn để yêu cầu NiFi xoá một
            # property đã set trước đó. LƯU Ý đã kiểm chứng bằng test PUT
            # trực tiếp: với property CÓ default value (NiFi tự động điền
            # lại, như "File Filter" của UnpackContent), null không xoá được
            # gì — NiFi coi đó là no-op và giữ nguyên giá trị cũ. Với property
            # đó, cách duy nhất chắc chắn là set một giá trị TƯỜNG MINH trong
            # `properties` (không dựa vào cơ chế null này) — xem
            # unpack_zip/unpack_tar dùng "File Filter": ".*" thay vì bỏ key.
            properties_payload: dict[str, str | None] = dict(properties)
            for key in extraneous_properties:
                properties_payload[key] = None
            api.request(
                "PUT",
                f"/processors/{identifier}",
                {
                    "revision": {"version": version},
                    "component": {
                        "id": identifier,
                        "config": {
                            "properties": properties_payload,
                            "autoTerminatedRelationships": auto_terminated_relationships,
                            "retriedRelationships": retried,
                            "retryCount": retry_count,
                            "concurrentlySchedulableTaskCount": concurrent_tasks,
                            "schedulingPeriod": scheduling_period,
                        },
                    },
                },
            )
            return identifier
    created = api.request(
        "POST",
        f"/process-groups/{group_id}/processors",
        {
            "revision": {"version": 0},
            "component": {
                "name": name,
                "type": processor_type,
                "bundle": {
                    "group": "org.apache.nifi",
                    "artifact": artifact,
                    "version": "2.10.0",
                },
                "position": {"x": x, "y": y},
                "config": {
                    "properties": dict(properties),
                    "schedulingPeriod": scheduling_period,
                    "schedulingStrategy": "TIMER_DRIVEN",
                    "executionNode": "ALL",
                    "concurrentlySchedulableTaskCount": concurrent_tasks,
                    "penaltyDuration": "30 sec",
                    "yieldDuration": "1 sec",
                    "bulletinLevel": "WARN",
                    "autoTerminatedRelationships": auto_terminated_relationships,
                    "retriedRelationships": retried,
                    "retryCount": retry_count,
                },
            },
        },
    )
    return component_id(created, f"created processor {name}")


def ensure_controller_service(
    api: NifiApiConnector,
    group_id: str,
    name: str,
    properties: Mapping[str, str],
) -> str:
    response = api.request(
        "GET",
        f"/flow/process-groups/{group_id}/controller-services",
        None,
    )
    services = require_list(response.get("controllerServices"), "controllerServices")
    for raw_service in services:
        service = require_object(raw_service, "controller service")
        component = require_object(service.get("component"), "controller service component")
        if component.get("name") == name:
            return component_id(service, f"controller service {name}")
    created = api.request(
        "POST",
        f"/process-groups/{group_id}/controller-services",
        {
            "revision": {"version": 0},
            "component": {
                "name": name,
                "type": "org.apache.nifi.processors.aws.credentials.provider.service.AWSCredentialsProviderControllerService",
                "bundle": {
                    "group": "org.apache.nifi",
                    "artifact": "nifi-aws-nar",
                    "version": "2.10.0",
                },
                "properties": dict(properties),
            },
        },
    )
    return component_id(created, f"created controller service {name}")


def enable_controller_service(api: NifiApiConnector, service_id: str) -> None:
    service = api.request("GET", f"/controller-services/{service_id}", None)
    component = require_object(service.get("component"), "controller service component")
    if component.get("state") == "ENABLED":
        return
    revision = require_object(service.get("revision"), "controller service revision")
    version = revision.get("version")
    if not isinstance(version, int):
        raise RuntimeError(f"NiFi controller service revision is invalid: id={service_id!r}")
    api.request(
        "PUT",
        f"/controller-services/{service_id}/run-status",
        {
            "revision": {"version": version},
            "state": "ENABLED",
            "disconnectedNodeAcknowledged": False,
        },
    )


def ensure_connection(
    api: NifiApiConnector,
    group_id: str,
    name: str,
    source_id: str,
    destination_id: str,
    relationships: list[str],
    source_type: str,
    destination_type: str,
    source_group_id: str,
    destination_group_id: str,
) -> None:
    _ENSURED_CONNECTIONS.setdefault(group_id, set()).add(name)
    flow = group_flow(api, group_id)
    for raw_connection in require_list(flow.get("connections"), "flow.connections"):
        connection = require_object(raw_connection, "connection")
        component = require_object(connection.get("component"), "connection component")
        if component.get("name") == name:
            identifier = component_id(connection, f"connection {name}")
            current_source = require_object(component.get("source"), f"connection {name} source")
            current_destination = require_object(
                component.get("destination"), f"connection {name} destination"
            )
            current_relationships = component.get("selectedRelationships")
            relationships_match = (
                not relationships and current_relationships is None
            ) or (
                isinstance(current_relationships, list)
                and set(current_relationships) == set(relationships)
            )
            if (
                current_source.get("id") == source_id
                and current_destination.get("id") == destination_id
                and relationships_match
            ):
                return
            if (
                current_source.get("id") != source_id
                or current_destination.get("id") != destination_id
            ):
                # NiFi không cho đổi source/destination của một connection đang
                # tồn tại (409 "conflicting Source ID"), chỉ đổi được
                # relationship. Đổi hai đầu thì phải xoá rồi tạo lại — xảy ra
                # khi bootstrap dựng lại một nhánh với processor mới.
                revision = require_object(
                    connection.get("revision"), f"connection {name} revision"
                )
                version = revision.get("version")
                if not isinstance(version, int):
                    raise RuntimeError(
                        f"NiFi connection revision is invalid: connection={name!r}"
                    )
                api.request(
                    "DELETE",
                    f"/connections/{identifier}?version={version}",
                    None,
                )
                break
            revision = require_object(connection.get("revision"), f"connection {name} revision")
            version = revision.get("version")
            if not isinstance(version, int):
                raise RuntimeError(f"NiFi connection revision is invalid: connection={name!r}")
            updated_component: dict[str, object] = {
                "id": identifier,
                "name": name,
                "source": {
                    "id": source_id,
                    "groupId": source_group_id,
                    "type": source_type,
                },
                "destination": {
                    "id": destination_id,
                    "groupId": destination_group_id,
                    "type": destination_type,
                },
            }
            if relationships:
                updated_component["selectedRelationships"] = relationships
            api.request(
                "PUT",
                f"/connections/{identifier}",
                {
                    "revision": {"version": version},
                    "component": updated_component,
                },
            )
            return
    api.request(
        "POST",
        f"/process-groups/{group_id}/connections",
        {
            "revision": {"version": 0},
            "component": {
                "name": name,
                "source": {
                    "id": source_id,
                    "groupId": source_group_id,
                    "type": source_type,
                },
                "destination": {
                    "id": destination_id,
                    "groupId": destination_group_id,
                    "type": destination_type,
                },
                "selectedRelationships": relationships,
                "backPressureObjectThreshold": 10000,
                "backPressureDataSizeThreshold": "1 GB",
                "flowFileExpiration": "0 sec",
                "prioritizers": [],
            },
        },
    )


def ensure_port(
    api: NifiApiConnector,
    group_id: str,
    name: str,
    port_type: str,
    x: float,
    y: float,
) -> str:
    if port_type not in {"input", "output"}:
        raise ValueError(f"NiFi port type must be input or output: value={port_type!r}")
    flow = group_flow(api, group_id)
    collection_name = "inputPorts" if port_type == "input" else "outputPorts"
    for raw_port in require_list(flow.get(collection_name), f"flow.{collection_name}"):
        port = require_object(raw_port, f"{port_type} port")
        component = require_object(port.get("component"), f"{port_type} port component")
        if component.get("name") == name:
            return component_id(port, f"{port_type} port {name}")
    created = api.request(
        "POST",
        f"/process-groups/{group_id}/{port_type}-ports",
        {
            "revision": {"version": 0},
            "component": {
                "name": name,
                "position": {"x": x, "y": y},
                "allowRemoteAccess": False,
            },
        },
    )
    return component_id(created, f"created {port_type} port {name}")


def set_process_group_state(api: NifiApiConnector, group_id: str, state: str) -> None:
    api.request(
        "PUT",
        f"/flow/process-groups/{group_id}",
        {"id": group_id, "state": state},
    )


def start_process_group(api: NifiApiConnector, group_id: str) -> None:
    set_process_group_state(api, group_id, "RUNNING")


def start_processor(api: NifiApiConnector, processor_id: str) -> None:
    """Start một processor đơn lẻ, không đụng tới group cha hay anh em nó.

    Dùng cho processor nằm trực tiếp ở `ingestion_id` — group đó bị STOPPED
    cả bootstrap để sửa an toàn và không bao giờ start lại nguyên khối, nên
    processor con của riêng nó (không thuộc subgroup nào) phải tự start.
    """
    entity = api.request("GET", f"/processors/{processor_id}", None)
    revision = require_object(entity.get("revision"), "processor revision")
    version = revision.get("version")
    if not isinstance(version, int):
        raise RuntimeError(f"NiFi processor revision is invalid: id={processor_id!r}")
    api.request(
        "PUT",
        f"/processors/{processor_id}/run-status",
        {"revision": {"version": version}, "state": "RUNNING", "disconnectedNodeAcknowledged": False},
    )


def await_group_stopped(
    api: NifiApiConnector, group_id: str, attempts: int = 60, delay_seconds: float = 1.0
) -> None:
    """NiFi từ chối sửa cấu hình processor đang chạy, và dừng là bất đồng bộ."""
    for _ in range(attempts):
        entity = api.request("GET", f"/process-groups/{group_id}", None)
        running = entity.get("runningCount")
        if isinstance(running, int) and running == 0:
            return
        time.sleep(delay_seconds)
    raise RuntimeError(
        f"NiFi process group did not stop in time: group_id={group_id!r}, attempts={attempts}"
    )


def entity_version(entity: Mapping[str, object], context: str) -> int:
    revision = require_object(entity.get("revision"), context)
    version = revision.get("version")
    if not isinstance(version, int):
        raise RuntimeError(f"NiFi entity revision is invalid: context={context!r}")
    return version


def prune_process_group(
    api: NifiApiConnector, group_id: str, keep_processor_ids: set[str]
) -> None:
    """Xoá processor và connection còn sót lại từ lần bootstrap trước.

    Bootstrap khớp component theo tên, nên khi luồng đổi hình dạng, bản cũ vẫn
    nằm đó và vẫn nối vào input port — mỗi FlowFile sẽ chạy hai luồng song song.
    Dọn là bắt buộc chứ không phải cho gọn.
    """
    flow = group_flow(api, group_id)
    stale: dict[str, str] = {}
    for raw_processor in require_list(flow.get("processors"), "flow.processors"):
        processor = require_object(raw_processor, "processor")
        identifier = component_id(processor, "processor")
        if identifier in keep_processor_ids:
            continue
        component = require_object(processor.get("component"), "processor component")
        stale[identifier] = str(component.get("name"))
    if not stale:
        return

    set_process_group_state(api, group_id, "STOPPED")
    connections = require_list(group_flow(api, group_id).get("connections"), "flow.connections")
    for raw_connection in connections:
        connection = require_object(raw_connection, "connection")
        component = require_object(connection.get("component"), "connection component")
        source = require_object(component.get("source"), "connection source")
        destination = require_object(component.get("destination"), "connection destination")
        if source.get("id") not in stale and destination.get("id") not in stale:
            continue
        identifier = component_id(connection, "connection")
        version = entity_version(connection, "stale connection revision")
        try:
            api.request("DELETE", f"/connections/{identifier}?version={version}", None)
        except RuntimeError as error:
            raise RuntimeError(
                "cannot delete a stale connection; empty its queue in the NiFi UI first "
                f"(or run `make down` to reset the flow): connection={component.get('name')!r}, "
                f"reason={error}"
            ) from error
    for identifier, name in stale.items():
        entity = api.request("GET", f"/processors/{identifier}", None)
        version = entity_version(entity, f"processor {name} revision")
        api.request("DELETE", f"/processors/{identifier}?version={version}", None)
        logger.info("removed stale processor from a previous flow", extra={"processor": name})


def prune_connections(api: NifiApiConnector, group_id: str) -> None:
    """Xoá connection còn sót từ lần bootstrap trước mà thiết kế hiện tại không
    còn khai. Gọi SAU mọi `ensure_connection` của group đó và TRƯỚC khi start.

    Song song với `prune_process_group` nhưng cho cạnh thay vì đỉnh: bootstrap
    khớp theo TÊN, nên bỏ một `ensure_connection` khỏi code không xoá được
    connection tương ứng trên cụm đang chạy — nó vẫn ở đó và FlowFile vẫn đi
    qua. Với self-loop retry thì hậu quả là vòng lặp vô hạn cũ vẫn sống nguyên
    dù code đã chuyển sang retry có trần.
    """
    keep = _ENSURED_CONNECTIONS.get(group_id, set())
    for raw_connection in require_list(
        group_flow(api, group_id).get("connections"), "flow.connections"
    ):
        connection = require_object(raw_connection, "connection")
        component = require_object(connection.get("component"), "connection component")
        name = component.get("name")
        if not isinstance(name, str) or name in keep:
            continue
        identifier = component_id(connection, "connection")
        version = entity_version(connection, f"connection {name} revision")
        try:
            api.request("DELETE", f"/connections/{identifier}?version={version}", None)
        except RuntimeError as error:
            raise RuntimeError(
                "cannot delete a stale connection; empty its queue in the NiFi UI first "
                f"(or run `make down` to reset the flow): connection={name!r}, "
                f"reason={error}"
            ) from error
        logger.info("removed a connection no longer in the flow", extra={"connection": name})


def bootstrap(
    api: NifiApiConnector,
    s3_access_key: str,
    s3_secret_key: str,
    s3_bucket: str,
    s3_key_prefix: str,
    s3_endpoint: str,
    internal_service_key: str,
    api_key: str,
) -> None:
    raw_root = f"{s3_key_prefix.strip('/') + '/' if s3_key_prefix else ''}raw/"
    root_entity = api.request("GET", "/flow/process-groups/root", None)
    root_flow = require_object(root_entity.get("processGroupFlow"), "root processGroupFlow")
    root_id = root_flow.get("id")
    if not isinstance(root_id, str):
        raise RuntimeError(f"NiFi root process group has no ID: response={root_entity!r}")

    ingestion_id = ensure_process_group(
        api,
        root_id,
        "Dataset Hub Ingestion",
        "Connector-owned ingestion. Byte lands in the raw S3 bucket; metadata commits through Storage API.",
        0.0,
        0.0,
    )
    # Dừng trước khi sửa: bootstrap là idempotent, nên nó phải chạy được trên
    # một cụm đang chạy chứ không chỉ trên cụm mới dựng.
    set_process_group_state(api, ingestion_id, "STOPPED")
    await_group_stopped(api, ingestion_id)
    # Nhánh folder cục bộ đã bị bỏ khỏi thiết kế: NiFi chạy trong container
    # nên nó chỉ đọc được thư mục của CHÍNH container đó, mà bind mount
    # ./data không tới nơi trong môi trường Docker lồng nhau — phải dựng một
    # tiến trình bridge `docker cp` file vào, tức là đã có một tiến trình
    # trên máy người dùng đụng được vào file rồi. Tiến trình đó gọi thẳng
    # scripts/upload_images.py là xong, ngắn hơn và không cần NiFi. Xoá ở
    # đây (không chỉ bỏ khỏi code) để cụm đã bootstrap trước đó cũng sạch.
    remove_process_group(api, ingestion_id, "Local Folder Source")
    # Group HTTP cũng đã bỏ: nó chưa bao giờ xử lý nguồn HTTP thật. Nguồn
    # kind="http"/"huggingface*" đi qua "Pull Sources" — ở đó `fetch_url` từ
    # claim response CHÍNH LÀ URL cần tải, nên một InvokeHTTP duy nhất phục
    # vụ được mọi kind. Group này chỉ còn là một InvokeHTTP trỏ
    # https://example.invalid, STOPPED từ đầu, chờ ai đó cấu hình tay —
    # đúng thứ thiết kế claim-based đã làm cho thừa.
    remove_process_group(api, ingestion_id, "HTTP Sources - Hugging Face and Kaggle")
    # Đổi tên = xoá group cũ + dựng group mới, vì bootstrap khớp theo tên. An
    # toàn ở đây vì mọi processor bên trong đều do bootstrap dựng lại nguyên
    # vẹn; chỉ mất flowfile đang nằm trong queue của group cũ, và
    # remove_process_group từ chối xoá nếu queue chưa rỗng.
    remove_process_group(api, ingestion_id, "S3 Sources")

    # Tên KHÔNG phải "S3 Sources" nữa: group này phục vụ MỌI kind
    # (s3/http/huggingface*), vì `fetch_url` trong claim response đã là URL
    # tải sẵn sàng dùng — một InvokeHTTP đủ cho tất cả. Tên cũ khiến người
    # đọc đi tìm một nhánh HTTP riêng không tồn tại.
    s3_id = ensure_process_group(
        api,
        ingestion_id,
        "Pull Sources",
        "Polls Storage API for claimed pull work (ingest_sources registered via "
        "POST /v1/datasets/{id}/sources) and fetches by presigned/resolve URL. "
        "dataset.id and source.system come from the claim response per item, "
        "not static config — safe to leave RUNNING.",
        -700.0,
        -250.0,
    )
    landing_id = ensure_process_group(
        api,
        ingestion_id,
        "Landing to Object Store",
        "Land bytes in the raw bucket, batch the item list, then commit to the "
        "Storage API. Hashing, probing and the copy into CAS happen server-side.",
        200.0,
        0.0,
    )
    landing_credentials = ensure_controller_service(
        api,
        landing_id,
        "Object Store Credentials",
        {
            "Access Key ID": s3_access_key,
            "Secret Access Key": s3_secret_key,
            "Use Default Credentials": "false",
            "Use Anonymous Credentials": "false",
        },
    )
    enable_controller_service(api, landing_credentials)
    # Không còn controller service S3 cho nhánh nguồn: NiFi tải bằng presigned
    # URL nên credential chỉ nằm ở Storage API, không nhân bản sang NiFi.
    s3_output = ensure_port(api, s3_id, "to-landing", "output", 800.0, 0.0)
    s3_quarantine = ensure_port(api, s3_id, "quarantine", "output", 800.0, 300.0)
    landing_input = ensure_port(api, landing_id, "ingest-content", "input", -350.0, 0.0)
    landing_quarantine = ensure_port(api, landing_id, "quarantine", "output", 1400.0, 350.0)

    # ListS3 không dùng được cho "kéo từ nguồn người dùng vừa đăng ký": nó là
    # source processor, `Bucket` của nó không nhận Expression Language theo từng
    # flowfile. Thay bằng: hỏi Storage API xem có việc gì -> tách từng việc ->
    # FetchS3Object với bucket/key lấy từ attribute (chỗ này EL chạy được).
    # InvokeHTTP với POST KHÔNG tự chạy được: nó cần một flowfile để kích hoạt
    # (chỉ GET/HEAD/DELETE/OPTIONS mới chạy không cần input). GenerateFlowFile
    # là cái nhịp — mỗi 30 giây đẻ một flowfile rỗng để đi hỏi việc.
    tick = ensure_processor(
        api,
        s3_id,
        "Poll tick",
        "org.apache.nifi.processors.standard.GenerateFlowFile",
        "nifi-standard-nar",
        {"File Size": "0B", "Batch Size": "1"},
        [],
        "30 sec",
        -350.0,
        0.0,
    )
    claim_work = ensure_processor(
        api,
        s3_id,
        "Claim pull work from Storage API",
        "org.apache.nifi.processors.standard.InvokeHTTP",
        "nifi-standard-nar",
        {
            "HTTP Method": "POST",
            "HTTP URL": f"{STORAGE_API_URL}/v1/ingest/sources/claim",
            "Request Content-Type": "application/json",
            "Response Body Ignored": "false",
            # Mỗi item chỉ giao cho một bên (FOR UPDATE SKIP LOCKED phía DB) nên
            # chạy nhiều node NiFi không kéo trùng object.
            "Response Generation Required": "false",
            # Route nội bộ (SERVICE_PATH_PREFIXES trong app.py) — xác thực bằng
            # secret dùng chung cho tiến trình, không phải X-API-Key theo user.
            "X-Service-Key": internal_service_key,
        },
        ["Original", "Retry", "No Retry", "Failure"],
        "0 sec",
        0.0,
        0.0,
    )
    split_work = ensure_processor(
        api,
        s3_id,
        "Split work items",
        "org.apache.nifi.processors.standard.SplitJson",
        "nifi-standard-nar",
        {"JsonPath Expression": "$.*"},
        ["original", "failure"],
        PIPELINE_SCHEDULING_PERIOD,
        350.0,
        0.0,
    )
    read_work = ensure_processor(
        api,
        s3_id,
        "Read work attributes",
        "org.apache.nifi.processors.standard.EvaluateJsonPath",
        "nifi-standard-nar",
        {
            "Destination": "flowfile-attribute",
            "source.id": "$.source_id",
            "item.index": "$.item_index",
            "source.kind": "$.kind",
            "source.locator": "$.locator",
            "source.bucket": "$.bucket",
            "source.fetch_url": "$.fetch_url",
            "dataset.id": "$.dataset_id",
            "source.system": "$.source_system",
            "source.created_by": "$.created_by",
        },
        ["failure", "unmatched"],
        PIPELINE_SCHEDULING_PERIOD,
        700.0,
        0.0,
    )
    # Item bị quarantine vẫn phải báo ngược cho Storage API — không báo thì
    # ingest_sources.status kẹt ở 'ready' vĩnh viễn nếu CÓ bất kỳ item nào
    # lỗi (link chết, không phải ảnh...), vì n_fetched chỉ đếm thành công.
    # `reason` đi qua QUERY STRING của URL, không phải request body: ở tầng
    # này flowfile vẫn giữ nguyên byte ảnh gốc (ReplaceText đổi content chỉ
    # xảy ra sau ở landing_id, sau khi land xong) — set request body ở đây
    # sẽ phá byte trước khi nó kịp ghi vào quarantine/ trên raw bucket.
    # Định nghĩa SỚM (trước check_dataset/fetch_s3) để cả nhánh "dataset
    # gone" lẫn "fetch failed" đều dùng chung được, mỗi nhánh chỉ cần một
    # UpdateAttribute nhỏ set "quarantine.reason" riêng trước khi vào đây.
    mark_quarantined = ensure_processor(
        api,
        s3_id,
        "Mark work item quarantined",
        "org.apache.nifi.processors.standard.InvokeHTTP",
        "nifi-standard-nar",
        {
            "HTTP Method": "POST",
            "HTTP URL": (
                f"{STORAGE_API_URL}/v1/ingest/sources/"
                "${source.id}/items/${item.index}/quarantined?reason=${quarantine.reason}"
            ),
            "Request Body Enabled": "false",
            # Route nội bộ (SERVICE_PATH_PREFIXES trong app.py) — xác thực bằng
            # secret dùng chung cho tiến trình, không phải X-API-Key theo user.
            "X-Service-Key": internal_service_key,
        },
        # "Original" (byte ảnh gốc, không đổi) đi tiếp tới s3_quarantine —
        # không auto-terminate. Kết quả gọi API (thành công hay không) chỉ
        # là best-effort báo tiến độ, không auto-terminate thì processor
        # thành Invalid vì các relationship này chưa từng nối đi đâu.
        ["Response", "Retry", "No Retry", "Failure"],
        "0 sec",
        700.0,
        400.0,
    )
    # filename ở processor riêng, SAU EvaluateJsonPath: `locator` với kind=s3 là
    # một key tương đối (vd some/prefix/img.jpg) nên chính nó đã là filename
    # hợp lý, nhưng với kind=http/huggingface `locator` là URL ĐẦY ĐỦ (xem
    # sources.py list_huggingface_source — locator = resolve URL) — gán thẳng
    # sẽ để nguyên cả URL làm original_name. Luôn cắt phần sau dấu '/' cuối để
    # cả hai trường hợp ra đúng tên file.
    #
    # Cắt query string (?X-Amz-...) TRƯỚC khi cắt theo '/': presigned URL từ
    # list_http_directory()/S3 source có query string dài, nếu không cắt thì
    # filename thành "abc.zip?X-Amz-Algorithm=..." — không kết thúc bằng
    # ".zip" thuần, khiến route_archive's endsWith('.zip') fail và archive
    # bị commit thẳng như 1 ảnh, quarantine với "corrupt:UnidentifiedImage-
    # Error" thay vì được bung. Xác nhận bằng test thật: zip cấu trúc
    # train/test qua presigned URL Viettel Cloud bị quarantine đúng kiểu này
    # trước khi thêm substringBefore('?').
    set_filename = ensure_processor(
        api,
        s3_id,
        "Derive filename from locator",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        {
            "filename": (
                "${source.locator:substringBefore('?'):substringAfterLast('/')}"
            )
        },
        [],
        PIPELINE_SCHEDULING_PERIOD,
        700.0,
        180.0,
    )
    # Dataset có thể bị xoá SAU khi item đã được claim nhưng TRƯỚC khi byte
    # kịp tải — delete_dataset() chỉ xoá PostgreSQL, không biết gì về flowfile
    # đang bay trong NiFi (không có cơ chế đẩy sự kiện ngược lại). Không kiểm
    # tra ở đây thì fetch_s3 vẫn tải nguyên byte từ nguồn ngoài (tốn băng
    # thông, có thể hàng trăm MB) rồi mới bị commit từ chối ở cuối chuỗi vì
    # /v1/ingest/commit gọi require_dataset() — quá muộn để tránh lãng phí.
    # Check rẻ (GET không byte) chặn sớm, trước khi tốn công fetch.
    check_dataset = ensure_processor(
        api,
        s3_id,
        "Check dataset still exists",
        "org.apache.nifi.processors.standard.InvokeHTTP",
        "nifi-standard-nar",
        {
            "HTTP Method": "GET",
            "HTTP URL": f"{STORAGE_API_URL}/v1/datasets/" + "${dataset.id}",
            "Response Body Ignored": "true",
            # /v1/datasets/{id} KHÔNG nằm trong SERVICE_PATH_PREFIXES (app.py)
            # nên xác thực bằng X-API-Key, không phải X-Service-Key như các
            # route ingest nội bộ khác trong file này. NiFi kiểm tra dataset
            # của MỌI user (không chỉ 1 người), nên api_key truyền vào đây
            # BẮT BUỘC là key của một tài khoản is_admin=true — key của user
            # thường sẽ bị 403 ngay khi NiFi gặp dataset không thuộc về họ,
            # làm nghẽn pipeline cho mọi dataset khác. Xem README để biết
            # cách cấp key admin cho NiFi.
            "X-API-Key": api_key,
        },
        ["Original"],
        PIPELINE_SCHEDULING_PERIOD,
        875.0,
        0.0,
        retried_relationships=["Retry"],
        retry_count=3,
        concurrent_tasks=NETWORK_BOUND_CONCURRENCY,
    )
    # InvokeHTTP chứ không FetchS3Object: NiFi 2.10 không có tuỳ chọn path-style
    # cho FetchS3Object, nên nó dùng virtual-host style — mà
    # `vtsai-datalake.os-north-1.viettelcloud.vn` không tồn tại trong DNS (đã
    # kiểm chứng bằng curl). Storage API trả presigned URL, NiFi chỉ GET; nhờ
    # vậy cùng một processor phục vụ cả nguồn S3 lẫn nguồn HTTP, và NiFi không
    # cần giữ credential S3 của nguồn.
    # "Retry"/"No Retry" KHÔNG được auto-terminate: chúng là phản hồi HTTP
    # thật từ nguồn (5xx / 4xx), không phải rác. Auto-terminate chúng nghĩa
    # là một link chết 404 làm flowfile biến mất lặng lẽ mà KHÔNG ai báo cho
    # ingest_sources — item giữ nguyên landed_at/quarantined_at NULL, và cơ
    # chế claim lại theo thời gian giao lại nó MỖI 5 PHÚT vĩnh viễn, nguồn
    # kẹt 'ready' mãi. Xác nhận bằng chính cụm đang chạy: relationship
    # "No Retry" và "Retry" đều autoTerminate=true trước sửa này.
    #
    # 5xx đi qua retry cấp processor (3 lần, penalize giữa các lần) rồi mới
    # rơi xuống connection "Retry" — cho nguồn chập chờn cơ hội tự phục hồi
    # mà vẫn có trần. 3 lần là con số cân với ngưỡng stale 5 phút của
    # claim_source_items: nhiều hơn thì tổng thời gian retry vượt ngưỡng và
    # item bị giao lại song song trong lúc lần retry cuối vẫn đang chạy.
    fetch_s3 = ensure_processor(
        api,
        s3_id,
        "Fetch source object",
        "org.apache.nifi.processors.standard.InvokeHTTP",
        "nifi-standard-nar",
        {
            "HTTP Method": "GET",
            "HTTP URL": "${source.fetch_url}",
            "Response Body Ignored": "false",
            "Socket Read Timeout": "120 secs",
        },
        ["Original"],
        PIPELINE_SCHEDULING_PERIOD,
        1050.0,
        0.0,
        retried_relationships=["Retry"],
        retry_count=3,
        concurrent_tasks=NETWORK_BOUND_CONCURRENCY,
    )
    # Lý do quarantine mang theo status code thật (`invokehttp.status.code`,
    # tên attribute đọc từ bytecode InvokeHTTP.class của NiFi 2.10, không
    # đoán) — "404" và "503" dẫn tới hai hành động sửa khác hẳn nhau, gộp cả
    # hai thành "fetch_failed" trần thì người dùng phải tự mò. Chỉ dùng chữ
    # cái/số/gạch dưới: giá trị này đi thẳng vào QUERY STRING của
    # mark_quarantined mà không qua bước URL-encode nào.
    mark_quarantine_reason_source_rejected = ensure_processor(
        api,
        s3_id,
        "Set quarantine reason (source rejected)",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        {"quarantine.reason": "fetch_failed_http_${invokehttp.status.code}"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        1250.0,
        250.0,
    )
    # Tách khỏi "dataset gone": 404 nghĩa là dataset ĐÃ BỊ XOÁ THẬT, còn 5xx /
    # lỗi mạng chỉ nghĩa là KHÔNG KIỂM ĐƯỢC. Gộp cả hai vào "dataset_deleted"
    # (hành vi cũ) là ghi một lý do SAI vào sổ: người đọc sẽ đi tìm ai đã xoá
    # dataset trong khi thật ra Storage API chỉ đang ốm.
    mark_quarantine_reason_check_failed = ensure_processor(
        api,
        s3_id,
        "Set quarantine reason (dataset check failed)",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        {"quarantine.reason": "dataset_check_failed_http_${invokehttp.status.code}"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        875.0,
        450.0,
    )
    mark_quarantine_reason_dataset_gone = ensure_processor(
        api,
        s3_id,
        "Set quarantine reason (dataset gone)",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        {"quarantine.reason": "dataset_deleted"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        875.0,
        300.0,
    )
    ensure_connection(
        api, s3_id, "tick -> claim", tick, claim_work, ["success"],
        "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "claim -> split", claim_work, split_work, ["Response"],
        "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "split -> read attributes", split_work, read_work, ["split"],
        "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "read -> derive filename", read_work, set_filename, ["matched"],
        "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "derive filename -> fetch", set_filename, check_dataset, ["success"],
        "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "dataset exists -> fetch", check_dataset, fetch_s3, ["Response"],
        "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "dataset gone -> reason", check_dataset, mark_quarantine_reason_dataset_gone,
        ["No Retry"], "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "dataset check failed -> reason", check_dataset,
        mark_quarantine_reason_check_failed, ["Failure", "Retry"],
        "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "reason -> mark quarantined (check failed)",
        mark_quarantine_reason_check_failed, mark_quarantined, ["success"],
        "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "reason -> mark quarantined (dataset)", mark_quarantine_reason_dataset_gone,
        mark_quarantined, ["success"], "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    # KHÔNG còn "Mark work item landed" gọi ngay sau HTTP fetch: "tải byte
    # thành công" (200 OK) không có nghĩa là "có ảnh hợp lệ vào registry" —
    # một file .zip toàn CSV/text vẫn tải về OK nhưng 0 ảnh thật. Trước đây
    # điều đó khiến n_fetched/status báo sai (done, 1/1) dù registry rỗng.
    # Giờ "landed"/"quarantined" chỉ được Storage API tự báo SAU KHI biết kết
    # quả commit thật — xem storage_api/ingest.py::report_source_outcomes,
    # gọi nội bộ, không qua NiFi nữa.
    ensure_connection(
        api, s3_id, "fetch -> landing output", fetch_s3, s3_output, ["Response"],
        "PROCESSOR", "OUTPUT_PORT", s3_id, s3_id
    )
    mark_quarantine_reason_fetch_failed = ensure_processor(
        api,
        s3_id,
        "Set quarantine reason (fetch failed)",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        {"quarantine.reason": "fetch_failed"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        1250.0,
        550.0,
    )
    ensure_connection(
        api, s3_id, "fetch failure -> reason", fetch_s3, mark_quarantine_reason_fetch_failed,
        ["Failure"], "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    # MỘT connection mang cả hai relationship, không phải hai connection cùng
    # cặp đầu-cuối: NiFi gộp nhiều relationship vào một connection, hai
    # connection trùng source+destination là cấu hình không hợp lệ.
    # "No Retry" = 4xx (sai vĩnh viễn, không retry). "Retry" ở đây là 5xx đã
    # cạn 3 lần retry cấp processor — cả hai đều là kết cục cuối cùng.
    ensure_connection(
        api, s3_id, "fetch rejected -> reason", fetch_s3, mark_quarantine_reason_source_rejected,
        ["No Retry", "Retry"], "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "reason -> mark quarantined (rejected)", mark_quarantine_reason_source_rejected,
        mark_quarantined, ["success"], "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "reason -> mark quarantined (fetch)", mark_quarantine_reason_fetch_failed,
        mark_quarantined, ["success"], "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "quarantined -> quarantine output", mark_quarantined, s3_quarantine,
        ["Original"], "PROCESSOR", "OUTPUT_PORT", s3_id, s3_id
    )


    # Nguồn HTTP/S3 có thể trỏ một archive (dataset.zip) thay vì một ảnh đơn.
    # expand_source() không mở URL ra để biết trước — comment ở sources.py nói
    # rõ "API không đoán nội dung sau URL" — nên việc phát hiện phải xảy ra ở
    # đây, SAU khi đã tải byte về, dựa theo đuôi filename. UnpackContent không
    # có auto-detect theo magic bytes ở NiFi 2.10 (đã kiểm bằng cách tạo thử
    # processor và đọc allowableValues qua REST API) — "use mime.type
    # attribute" là lựa chọn còn lại ngoài chỉ định cứng zip/tar, nhưng
    # InvokeHTTP không tự set mime.type từ Content-Type response, nên chọn
    # cứng Packaging Format theo route thay vì dựa vào attribute không đảm
    # bảo có mặt.
    route_archive = ensure_processor(
        api,
        landing_id,
        "Route archive vs single file",
        "org.apache.nifi.processors.standard.RouteOnAttribute",
        "nifi-standard-nar",
        {
            "Routing Strategy": "Route to Property name",
            "is_zip": "${filename:toLower():endsWith('.zip')}",
            # CHỈ tar THUẦN (không nén thêm) — UnpackContent Packaging
            # Format="tar" đọc byte tar trực tiếp, KHÔNG tự gunzip trước.
            # Trước đây is_tar còn khớp cả '.tar.gz'/'.tgz' rồi route thẳng
            # vào unpack_tar — SAI, khiến TarUnpacker nhận byte gzip thô,
            # thất bại và route vào failure/quarantine. Xác nhận bằng test
            # thật: link chứa faces.tar.gz bị quarantine toàn bộ, 0 ảnh nào
            # trong đó được tách ra dù archive hợp lệ. '.tar.gz'/'.tgz' giờ
            # đi qua is_gzip (giải nén gzip trước) rồi mới quay lại route
            # này lần nữa, lúc đó mới khớp is_tar.
            "is_tar": "${filename:toLower():endsWith('.tar')}",
            # 3 route RIÊNG BIỆT thay vì gộp 1 "is_gzip" — mỗi đuôi cần một
            # cách cắt tên khác nhau sau khi giải nén (xem 3 processor rename
            # tương ứng bên dưới), và EL lồng nhiều ifElse trong MỘT biểu
            # thức đã CHỨNG MINH dễ viết sai theo cách khó nhận ra (2 lần
            # trước trong cùng file này: NiFi âm thầm in thẳng phần code sai
            # cú pháp ra làm literal text thay vì báo lỗi rõ ràng) — tách
            # route giữ mỗi biểu thức đơn giản, tự kiểm chứng được bằng mắt.
            #
            # THỨ TỰ LOẠI TRỪ bắt buộc: RouteOnAttribute route tới TẤT CẢ
            # property khớp true cùng lúc (không phải "khớp cái đầu tiên rồi
            # dừng") — ".tar.gz" tự nó cũng kết thúc bằng ".gz", nên
            # is_gz_plain PHẢI loại trừ nó bằng "not", nếu không "abc.tar.gz"
            # sẽ bị xử lý SONG SONG bởi cả is_tar_gz lẫn is_gz_plain, nhân
            # đôi ảnh — đúng cơ chế đã gây bug double-commit trước đó (khác
            # nguyên nhân, cùng hậu quả). ".tgz" KHÔNG kết thúc bằng ".gz"
            # (là ".tgz" nguyên khối, không phải "*.gz") nên không đụng
            # is_gz_plain, không cần loại trừ thêm.
            "is_tar_gz": "${filename:toLower():endsWith('.tar.gz')}",
            "is_tgz": "${filename:toLower():endsWith('.tgz')}",
            "is_gz_plain": (
                "${filename:toLower():endsWith('.gz')"
                ":and(${filename:toLower():endsWith('.tar.gz'):not()})}"
            ),
        },
        # "unmatched" đi tiếp vào build_landing_key qua connection thật (không
        # phải archive thì land thẳng như trước) — không auto-terminate ở đây,
        # nếu không NiFi từ chối PUT vì relationship vừa auto-terminate vừa có
        # connection cùng lúc (400 "Cannot automatically terminate").
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -700.0,
        0.0,
    )
    # KHÔNG lọc theo đuôi file ở đây (đã bỏ File Filter): UnpackContent không
    # có tín hiệu nào phân biệt được "0 entry khớp filter" với "có entry
    # khớp" (fragment.count đếm MỌI entry trong archive, kể cả loại filter
    # bỏ) — không cách nào phát hiện "archive rỗng ảnh" để báo quarantine ở
    # tầng NiFi. Thay vào đó để MỌI file đi tiếp tới commit; probe_image() ở
    # Storage API đã tự quyết định đâu là ảnh hợp lệ, đúng triết lý "server
    # tự xác minh, không tin đuôi file" (ARCHITECTURE.md §4 Step 4) — file
    # .data/.names/.csv trong archive sẽ tự rớt vào quarantine ở đó, và
    # report_source_outcomes() báo ngược đúng kết quả cho ingest_sources.
    unpack_zip = ensure_processor(
        api,
        landing_id,
        "Unpack zip archive",
        "org.apache.nifi.processors.standard.UnpackContent",
        "nifi-standard-nar",
        # File Filter set TƯỜNG MINH thành ".*" (default thật của property
        # này), không bỏ hẳn key: NiFi REST API không xoá property khi PUT
        # thiếu key hay gửi null — nó coi đó là no-op, giữ nguyên giá trị cũ.
        # Xác nhận bằng test PUT trực tiếp — gửi null không đổi được gì.
        {"Packaging Format": "zip", "File Filter": ".*"},
        # "original" (zip gốc sau khi bung xong) không cần giữ — dữ liệu đã ở
        # dạng file con. "failure" (zip hỏng) đi quarantine, không auto-
        # terminate, để không mất provenance khi archive lỗi.
        ["original"],
        PIPELINE_SCHEDULING_PERIOD,
        -350.0,
        -150.0,
    )
    unpack_tar = ensure_processor(
        api,
        landing_id,
        "Unpack tar archive",
        "org.apache.nifi.processors.standard.UnpackContent",
        "nifi-standard-nar",
        {"Packaging Format": "tar", "File Filter": ".*"},
        ["original"],
        PIPELINE_SCHEDULING_PERIOD,
        -350.0,
        150.0,
    )
    # File nén gzip ('.tar.gz', '.tgz', '.gz' trần) — UnpackContent KHÔNG tự
    # gunzip, phải giải nén tường minh bằng CompressContent trước rồi mới
    # quay lại route_archive để nhận diện lại (đệ quy, giống zip-trong-zip).
    # Không hỗ trợ '.tar.Z'/'.Z' (nén bằng thuật toán "compress" LZW cổ
    # điển): đã kiểm chứng CompressContent NiFi 2.10 CHỈ hỗ trợ gzip/
    # deflate/bzip2/xz/lzma/snappy/lz4/zstd/brotli — không có 'Z' trong danh
    # sách COMPRESSION_FORMAT_* của processor thật (đọc trực tiếp bytecode
    # class, không đoán). File .tar.Z sẽ rơi vào "unmatched" -> land thẳng
    # như 1 file nhị phân bình thường, probe_image() tự quarantine nó vì
    # không phải ảnh — không mất provenance, chỉ không tách được ảnh bên
    # trong. Chấp nhận giới hạn này: định dạng .Z gần như đã lỗi thời.
    #
    # BA CẶP (decompress + rename) RIÊNG cho 3 đuôi, KHÔNG gộp bằng EL lồng
    # nhau: CompressContent's "Update Filename" chỉ biết cắt đúng đuôi
    # ".gz" (xác nhận qua bytecode — literal ".gz" duy nhất, không có nhánh
    # cho ".tgz"), nên phải tự đặt tên rõ ràng cho từng trường hợp thay vì
    # dựa vào nó hoặc viết một biểu thức ifElse lồng phức tạp (rủi ro cú
    # pháp cao — 2 lần trước trong file này NiFi đã âm thầm in thẳng code
    # sai cú pháp ra làm literal text thay vì báo lỗi).
    decompress_tar_gz = ensure_processor(
        api,
        landing_id,
        "Decompress .tar.gz",
        "org.apache.nifi.processors.standard.CompressContent",
        "nifi-standard-nar",
        {"Mode": "decompress", "Compression Format": "gzip", "Update Filename": "false"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -350.0,
        300.0,
    )
    rename_tar_gz = ensure_processor(
        api,
        landing_id,
        "Rename .tar.gz to .tar",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        # "foo.tar.gz" -> "foo.tar": substringBeforeLast('.') cắt 1 lần cho
        # "foo.tar.gz" -> "foo.tar" (bỏ ".gz") — ĐÃ ĐỦ, không cần cắt 2 lần.
        # (Từng định dùng substring(0, length():minus(3)) nhưng đó là EL
        # LỒNG ${...} bên trong tham số của biểu thức ${...} khác — chính
        # loại cú pháp đã gây lỗi 2 lần trước; bỏ hẳn theo hướng đó.)
        {"filename": "${filename:substringBeforeLast('.')}"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -150.0,
        250.0,
    )
    decompress_tgz = ensure_processor(
        api,
        landing_id,
        "Decompress .tgz",
        "org.apache.nifi.processors.standard.CompressContent",
        "nifi-standard-nar",
        {"Mode": "decompress", "Compression Format": "gzip", "Update Filename": "false"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -350.0,
        450.0,
    )
    rename_tgz = ensure_processor(
        api,
        landing_id,
        "Rename .tgz to .tar",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        # "foo.tgz" -> "foo.tar": substringBeforeLast('.') cắt "foo.tgz"
        # thành "foo" (bỏ ".tgz"), nối lại ".tar".
        {"filename": "${filename:substringBeforeLast('.')}.tar"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -150.0,
        400.0,
    )
    decompress_gz_plain = ensure_processor(
        api,
        landing_id,
        "Decompress .gz",
        "org.apache.nifi.processors.standard.CompressContent",
        "nifi-standard-nar",
        # Update Filename=true AN TOÀN ở đây: đã loại trừ .tar.gz qua route
        # is_gz_plain (xem route_archive), nên "Update Filename" chỉ còn gặp
        # đúng trường hợp nó xử lý đúng — cắt ".gz" ở cuối, không cần
        # UpdateAttribute riêng.
        {"Mode": "decompress", "Compression Format": "gzip", "Update Filename": "true"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -350.0,
        600.0,
    )
    # UnpackContent tự set 2 core attribute chuẩn khi bung một entry: `path`
    # (đường dẫn thư mục TƯƠNG ĐỐI của entry đó bên trong archive, vd
    # "train/images/") và `filename` (tên file, không kèm thư mục) — xác
    # nhận bằng cách đọc bytecode CoreAttributes.PATH/CoreAttributes.FILENAME
    # trong UnpackContent$ZipUnpacker$ZipInputStreamCallback.class thật của
    # NiFi 2.10.0, không đoán từ tài liệu. Ghi `path` đó vào source.path
    # NGAY SAU khi bung — đây là nơi DUY NHẤT thông tin thư mục gốc còn tồn
    # tại; sau khi qua route_archive lần nữa (bung đệ quy) hoặc build_landing_key,
    # `path` bị ghi đè bởi chính landing key mới nên phải chốt lại trước.
    #
    # GIỚI HẠN ĐÃ BIẾT (chấp nhận, không sửa — xác nhận với người yêu cầu
    # tính năng): archive LỒNG TRONG archive (vd "val/nested.zip" nằm trong
    # zip cha) — mỗi lần UnpackContent bung, `path` được NiFi TÍNH LẠI THEO
    # CHÍNH archive con đó, không cộng dồn tiền tố thư mục của archive cha.
    # Ảnh bên trong "val/nested.zip" sẽ có source.path bắt đầu lại từ gốc
    # (vd "images/d.jpg", MẤT tiền tố "val/"), nên detect_split_from_path()
    # không đoán được split cho những ảnh đó — ảnh vẫn được lấy đủ (không
    # mất dữ liệu), chỉ mất khả năng gợi ý split ở đúng trường hợp hiếm này.
    # Muốn sửa triệt để cần một attribute riêng tích luỹ path qua từng tầng
    # đệ quy — không làm vì độ phức tạp không tương xứng với tần suất gặp
    # (archive lồng archive theo cấu trúc split là bất thường trong thực
    # tế).
    # ${path} là CoreAttributes.PATH — GIÁ TRỊ KHÔNG NHẤT QUÁN giữa 2
    # unpacker, xác nhận bằng test thật: ZipUnpacker trả path KHÔNG có dấu
    # '/' cuối (vd "train/images"), TarUnpacker trả CÓ dấu '/' cuối (vd
    # "faces/an2i/") — nối cứng "${path}/${filename}" đúng cho zip nhưng ra
    # "faces/an2i//x.pgm" (2 dấu '/') cho tar. RouteOnAttribute rẽ theo
    # endsWith('/') RỒI 2 UpdateAttribute riêng — không dùng ifElse với
    # biểu thức ${...} lồng bên trong tham số: tài liệu EL chính thức
    # (expression-language-guide.html, đọc trực tiếp từ NiFi 2.10.0) chỉ
    # đưa ví dụ ifElse với LITERAL STRING làm tham số ('a','b'), không có
    # ví dụ nào dùng ${...} động — 2 lần thử theo hướng đó trước đây đều
    # sai theo cách khó nhận ra (NiFi không báo lỗi cú pháp, chỉ cho ra kết
    # quả sai lặng lẽ), nên không tin dùng nữa dù "trông có vẻ đúng".
    route_by_path_suffix = ensure_processor(
        api,
        landing_id,
        "Route by path trailing slash",
        "org.apache.nifi.processors.standard.RouteOnAttribute",
        "nifi-standard-nar",
        {
            "Routing Strategy": "Route to Property name",
            "has_trailing_slash": "${path:endsWith('/')}",
        },
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -350.0,
        0.0,
    )
    tag_unpacked_path_with_slash = ensure_processor(
        api,
        landing_id,
        "Tag path (already has slash)",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        {"source.path": "${path}${filename}", "source.type": "archive-entry"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -150.0,
        -50.0,
    )
    tag_unpacked_path_no_slash = ensure_processor(
        api,
        landing_id,
        "Tag path (needs slash)",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        {"source.path": "${path}/${filename}", "source.type": "archive-entry"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -150.0,
        50.0,
    )
    # NiFi không hash, không probe, không dựng CAS key nữa. Nó đưa byte vào
    # landing rồi báo cho Storage API biết chỗ. Hash và metadata do server tính
    # từ chính byte đã nằm trên object store — xem VERSIONING.md T1–T3.
    build_landing_key = ensure_processor(
        api,
        landing_id,
        "Build landing key",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        {
            "source.system": "${source.system:replaceEmpty('unknown')}",
            "landing.key": (
                raw_root + "landing/dt=${now():format('yyyy-MM-dd')}"
                "/src=${source.system:replaceEmpty('unknown')}"
                "/${uuid}.${filename:substringAfterLast('.'):toLower()}"
            ),
            # Bin theo cả dataset lẫn nguồn: một batch phải thuần một dataset và
            # một source_system, nếu không hai thuộc tính đó biến mất lúc merge.
            "bin.key": "${dataset.id}|${source.system:replaceEmpty('unknown')}",
        },
        [],
        PIPELINE_SCHEDULING_PERIOD,
        0.0,
        0.0,
    )
    land_object = ensure_processor(
        api,
        landing_id,
        "Land bytes in raw bucket",
        "org.apache.nifi.processors.aws.s3.PutS3Object",
        "nifi-aws-nar",
        {
            "Bucket": s3_bucket,
            "Object Key": "${landing.key}",
            "Region": "us-east-1",
            "AWS Credentials Provider Service": landing_credentials,
            # Bỏ dòng này khi trỏ AWS S3 thật: AWS tự resolve theo Region, không
            # cần Endpoint Override URL. Đây là chỗ duy nhất trong flow NiFi
            # biết tới endpoint S3-compatible không phải AWS (Viettel Cloud).
            "Endpoint Override URL": s3_endpoint,
            "Use Path Style Access": "true",
            # AWS SDK v2 (Java) mặc định PUT bằng aws-chunked streaming
            # signature. Viettel Cloud trả 400 rỗng với kiểu PUT đó — cùng lý
            # do storage_api/s3.py phải tắt payload_signing_enabled phía boto3.
            "Use Chunked Encoding": "false",
            "Multipart Threshold": "100 MB",
            "Multipart Part Size": "50 MB",
        },
        [],
        PIPELINE_SCHEDULING_PERIOD,
        350.0,
        0.0,
        concurrent_tasks=NETWORK_BOUND_CONCURRENCY,
    )
    # Nhãn tự động (kind="huggingface-labels", PHA 2) rẽ khỏi đường ảnh ngay
    # sau khi land — không probe ảnh, không gộp batch, gọi thẳng
    # commit-label cho TỪNG file một (server tự đoán task/format, validate,
    # commit trong 1 lần gọi — xem storage_api/annotation_auto.py). Ảnh vẫn
    # đi tiếp đường cũ (item_metadata -> merge_batch -> ...).
    route_by_kind = ensure_processor(
        api,
        landing_id,
        "Route image vs label",
        "org.apache.nifi.processors.standard.RouteOnAttribute",
        "nifi-standard-nar",
        {
            "Routing Strategy": "Route to Property name",
            "is_label": "${source.kind:equals('huggingface-labels')}",
            "is_parquet": "${source.kind:equals('huggingface-parquet')}",
        },
        [],
        PIPELINE_SCHEDULING_PERIOD,
        550.0,
        0.0,
    )
    # Endpoint tự đủ: commit_auto_label_item() bên trong đã tự gọi
    # mark_source_item_landed/quarantined (xem app.py) trước khi trả response
    # — NiFi không cần làm gì thêm với body trả về, mọi relationship
    # auto-terminate. Chấp nhận trade-off: nếu chính request POST này lỗi
    # tầng HTTP (mất mạng, 5xx thật), item đó không được báo lại và
    # ingest_sources kẹt ở 'ready' — hiếm, và không tệ hơn hành vi cũ trước
    # khi có report_source_outcomes.
    commit_label = ensure_processor(
        api,
        landing_id,
        "Commit auto-detected label",
        "org.apache.nifi.processors.standard.InvokeHTTP",
        "nifi-standard-nar",
        {
            "HTTP Method": "POST",
            "HTTP URL": (
                f"{STORAGE_API_URL}/v1/ingest/sources/"
                "${source.id}/items/${item.index}/commit-label"
            ),
            "Request Content-Type": "application/json",
            # Route nội bộ (SERVICE_PATH_PREFIXES trong app.py) — xác thực bằng
            # secret dùng chung cho tiến trình, không phải X-API-Key theo user.
            "X-Service-Key": internal_service_key,
        },
        ["Original", "Response", "Retry", "No Retry", "Failure"],
        PIPELINE_SCHEDULING_PERIOD,
        700.0,
        250.0,
        retried_relationships=["Retry"],
        retry_count=3,
    )
    build_commit_label_body = ensure_processor(
        api,
        landing_id,
        "Build commit-label request body",
        "org.apache.nifi.processors.standard.ReplaceText",
        "nifi-standard-nar",
        {
            "Replacement Strategy": "Always Replace",
            "Evaluation Mode": "Entire text",
            "Replacement Value": (
                '{"dataset_id":"${dataset.id}",'
                '"source_system":"${source.system:replaceEmpty(\'unknown\'):escapeJson()}",'
                '"original_name":"${filename:escapeJson()}",'
                '"landing_key":"${landing.key:escapeJson()}",'
                '"created_by":"${source.created_by:replaceEmpty(\'nifi\'):escapeJson()}"}'
            ),
        },
        ["failure"],
        PIPELINE_SCHEDULING_PERIOD,
        550.0,
        250.0,
    )
    # Parquet-only (kind="huggingface-parquet"): file .parquet nguyên vẹn đã
    # land, không probe như ảnh (nó không phải ảnh) — gọi thẳng commit-parquet
    # cho TỪNG file, server tự mở bằng pyarrow, tách ảnh+nhãn bên trong
    # (xem storage_api/parquet_split.py). Cùng cấu trúc với nhánh label ở
    # trên: request tự đủ, mọi relationship auto-terminate.
    build_commit_parquet_body = ensure_processor(
        api,
        landing_id,
        "Build commit-parquet request body",
        "org.apache.nifi.processors.standard.ReplaceText",
        "nifi-standard-nar",
        {
            "Replacement Strategy": "Always Replace",
            "Evaluation Mode": "Entire text",
            "Replacement Value": (
                '{"dataset_id":"${dataset.id}",'
                '"source_system":"${source.system:replaceEmpty(\'unknown\'):escapeJson()}",'
                '"landing_key":"${landing.key:escapeJson()}",'
                '"created_by":"${source.created_by:replaceEmpty(\'nifi\'):escapeJson()}",'
                '"original_name":"${filename:escapeJson()}"}'
            ),
        },
        ["failure"],
        PIPELINE_SCHEDULING_PERIOD,
        550.0,
        500.0,
    )
    commit_parquet = ensure_processor(
        api,
        landing_id,
        "Commit parquet source",
        "org.apache.nifi.processors.standard.InvokeHTTP",
        "nifi-standard-nar",
        {
            "HTTP Method": "POST",
            "HTTP URL": (
                f"{STORAGE_API_URL}/v1/ingest/sources/"
                "${source.id}/items/${item.index}/commit-parquet"
            ),
            "Request Content-Type": "application/json",
            # File Parquet có thể hàng trăm MB, tách hàng nghìn ảnh bên
            # trong — timeout mặc định (ngắn) không đủ.
            "Socket Read Timeout": "1800 secs",
            # Route nội bộ (SERVICE_PATH_PREFIXES trong app.py) — xác thực bằng
            # secret dùng chung cho tiến trình, không phải X-API-Key theo user.
            "X-Service-Key": internal_service_key,
        },
        ["Original", "Response", "Retry", "No Retry", "Failure"],
        PIPELINE_SCHEDULING_PERIOD,
        700.0,
        500.0,
        retried_relationships=["Retry"],
        retry_count=3,
    )
    item_metadata = ensure_processor(
        api,
        landing_id,
        "Replace byte content with commit item",
        "org.apache.nifi.processors.standard.ReplaceText",
        "nifi-standard-nar",
        {
            "Replacement Strategy": "Always Replace",
            "Evaluation Mode": "Entire text",
            # source.id/item.index nhúng vào attrs TRƯỚC khi merge_batch gộp
            # nhiều flowfile thành một — sau merge, flowfile attribute riêng
            # của từng item con biến mất, chỉ còn JSON payload là nơi giữ
            # được identity để Storage API báo ngược đúng item nào cho
            # ingest_sources (xem run_batch -> report_source_outcomes).
            "Replacement Value": "{\"landing_key\":\"${landing.key:escapeJson()}\",\"original_name\":\"${filename:escapeJson()}\",\"original_path\":\"${source.path:escapeJson()}\",\"attrs\":{\"source_type\":\"${source.type:replaceEmpty('unknown'):escapeJson()}\",\"source_id\":\"${source.id:escapeJson()}\",\"item_index\":\"${item.index:escapeJson()}\"}}",
        },
        [],
        PIPELINE_SCHEDULING_PERIOD,
        700.0,
        0.0,
    )
    merge_batch = ensure_processor(
        api,
        landing_id,
        "Batch commit items",
        "org.apache.nifi.processors.standard.MergeContent",
        "nifi-standard-nar",
        {
            "Merge Strategy": "Bin-Packing Algorithm",
            "Merge Format": "Binary Concatenation",
            "Correlation Attribute Name": "bin.key",
            "Minimum Number of Entries": "1",
            "Maximum Number of Entries": "128",
            "Max Bin Age": "10 sec",
            "Delimiter Strategy": "Text",
            "Header": "[",
            "Footer": "]",
            "Demarcator": ",",
        },
        ["original"],
        PIPELINE_SCHEDULING_PERIOD,
        1000.0,
        0.0,
    )
    wrap_head = ensure_processor(
        api,
        landing_id,
        "Open batch envelope",
        "org.apache.nifi.processors.standard.ReplaceText",
        "nifi-standard-nar",
        {
            "Replacement Strategy": "Prepend",
            "Evaluation Mode": "Entire text",
            "Replacement Value": "{\"batch_id\":\"${uuid}\",\"dataset_id\":\"${dataset.id}\",\"source_system\":\"${source.system:replaceEmpty('unknown'):escapeJson()}\",\"items\":",
        },
        [],
        PIPELINE_SCHEDULING_PERIOD,
        1300.0,
        0.0,
    )
    wrap_tail = ensure_processor(
        api,
        landing_id,
        "Close batch envelope",
        "org.apache.nifi.processors.standard.ReplaceText",
        "nifi-standard-nar",
        {
            "Replacement Strategy": "Append",
            "Evaluation Mode": "Entire text",
            "Replacement Value": "}",
        },
        [],
        PIPELINE_SCHEDULING_PERIOD,
        1600.0,
        0.0,
    )
    # Nhánh landing hỏng (zip hỏng, PUT S3 lỗi...) trước đây chỉ ghi byte ra
    # raw/quarantine/ rồi im lặng: item nguồn không được báo gì, phải đợi lưới
    # an toàn claim_count nhặt sau ~25 phút và ghi một lý do SAI
    # ("abandoned_after_5_claims") cho một nguyên nhân đã biết rõ. Đo thật:
    # 5.752 object trên raw/quarantine/ nhưng chỉ 3.961 dòng ingest_quarantine.
    #
    # Chỉ nối được cho các bước TRƯỚC MergeContent: sau khi merge, attribute
    # riêng của từng item (source.id/item.index) không còn tồn tại — nên lỗi
    # của merge/envelope/commit vẫn đi thẳng ra port như cũ, và item của chúng
    # vẫn resolve bằng lưới an toàn.
    #
    # Request Body Enabled=false: flowfile ở đây còn nguyên byte gốc, đụng vào
    # body là phá byte trước khi nó kịp ghi vào quarantine/ trên raw bucket.
    report_landing_failure = ensure_processor(
        api,
        landing_id,
        "Report landing failure",
        "org.apache.nifi.processors.standard.InvokeHTTP",
        "nifi-standard-nar",
        {
            "HTTP Method": "POST",
            "HTTP URL": (
                f"{STORAGE_API_URL}/v1/ingest/sources/"
                "${source.id}/items/${item.index}/quarantined"
                "?reason=landing_pipeline_failed"
            ),
            "Request Body Enabled": "false",
            "X-Service-Key": internal_service_key,
        },
        # "Original" (byte gốc) đi tiếp ra port quarantine. Kết quả gọi API chỉ
        # là báo sổ best-effort nên auto-terminate hết.
        ["Response", "Retry", "No Retry", "Failure"],
        PIPELINE_SCHEDULING_PERIOD,
        1400.0,
        350.0,
        retried_relationships=["Retry"],
        retry_count=3,
    )
    commit_metadata = ensure_processor(
        api,
        landing_id,
        "Commit batch to Storage API",
        "org.apache.nifi.processors.standard.InvokeHTTP",
        "nifi-standard-nar",
        {
            "HTTP Method": "POST",
            "HTTP URL": f"{STORAGE_API_URL}/v1/ingest/commit",
            "Request Content-Type": "application/json",
            "Response Body Ignored": "false",
            "Socket Read Timeout": "600 secs",
            # Route nội bộ (SERVICE_PATH_PREFIXES trong app.py) — xác thực bằng
            # secret dùng chung cho tiến trình, không phải X-API-Key theo user.
            "X-Service-Key": internal_service_key,
        },
        ["Original", "Response"],
        PIPELINE_SCHEDULING_PERIOD,
        1900.0,
        0.0,
        retried_relationships=["Retry"],
        retry_count=3,
    )

    prune_process_group(
        api,
        s3_id,
        {
            tick, claim_work, split_work, read_work, set_filename, check_dataset, fetch_s3,
            mark_quarantined, mark_quarantine_reason_dataset_gone,
            mark_quarantine_reason_fetch_failed, mark_quarantine_reason_source_rejected,
            mark_quarantine_reason_check_failed,
        },
    )
    prune_process_group(
        api,
        landing_id,
        {
            route_archive,
            unpack_zip,
            unpack_tar,
            decompress_tar_gz,
            rename_tar_gz,
            decompress_tgz,
            rename_tgz,
            decompress_gz_plain,
            route_by_path_suffix,
            tag_unpacked_path_with_slash,
            tag_unpacked_path_no_slash,
            build_landing_key,
            land_object,
            route_by_kind,
            build_commit_label_body,
            commit_label,
            build_commit_parquet_body,
            commit_parquet,
            item_metadata,
            report_landing_failure,
            merge_batch,
            wrap_head,
            wrap_tail,
            commit_metadata,
        },
    )

    ensure_connection(
        api, landing_id, "input -> route archive", landing_input, route_archive, [],
        "INPUT_PORT", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "not an archive -> landing key", route_archive, build_landing_key,
        ["unmatched"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "zip -> unpack", route_archive, unpack_zip,
        ["is_zip"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "tar -> unpack", route_archive, unpack_tar,
        ["is_tar"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "tar.gz -> decompress", route_archive, decompress_tar_gz,
        ["is_tar_gz"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "decompressed tar.gz -> rename", decompress_tar_gz, rename_tar_gz,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "renamed tar.gz -> route archive again", rename_tar_gz, route_archive,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "tgz -> decompress", route_archive, decompress_tgz,
        ["is_tgz"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "decompressed tgz -> rename", decompress_tgz, rename_tgz,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "renamed tgz -> route archive again", rename_tgz, route_archive,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "gz plain -> decompress", route_archive, decompress_gz_plain,
        ["is_gz_plain"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    # .gz trần (không phải .tar.gz/.tgz) không cần rename riêng —
    # CompressContent's Update Filename=true tự cắt đúng ".gz" (đã loại trừ
    # trường hợp .tar.gz qua is_gz_plain ở route_archive). Kết quả có thể
    # là archive khác (hiếm, vd "data.zip.gz") nên vẫn quay lại route_archive
    # để nhận diện lại, không đi thẳng build_landing_key.
    ensure_connection(
        api, landing_id, "decompressed gz plain -> route archive again", decompress_gz_plain, route_archive,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "unzipped file -> route by path suffix", unpack_zip, route_by_path_suffix,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "untarred file -> route by path suffix", unpack_tar, route_by_path_suffix,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "path has slash -> tag with slash", route_by_path_suffix, tag_unpacked_path_with_slash,
        ["has_trailing_slash"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "path no slash -> tag no slash", route_by_path_suffix, tag_unpacked_path_no_slash,
        ["unmatched"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    # Quay LẠI route_archive (không đi thẳng build_landing_key): entry vừa
    # bung ra có thể chính nó lại là archive (zip trong zip, tar.gz trong
    # zip...) — route_archive route theo route_archive("${filename}") lần
    # nữa, is_zip/is_tar khớp thì unpack tiếp, không khớp thì tự nhiên rơi
    # vào "unmatched" -> build_landing_key như file lá thật sự. Không giới
    # hạn độ sâu tường minh: NiFi tự chặn vòng lặp vô hạn bằng backpressure
    # của connection nếu có archive zip-bomb (999999999 lớp lồng nhau) —
    # chấp nhận rủi ro đó thay vì thêm đếm tầng phức tạp, vì thực tế dataset
    # ảnh không ai lồng archive quá vài lớp.
    ensure_connection(
        api, landing_id, "tagged entry (slash) -> route archive again", tag_unpacked_path_with_slash, route_archive,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "tagged entry (no slash) -> route archive again", tag_unpacked_path_no_slash, route_archive,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "corrupt zip -> quarantine", unpack_zip, report_landing_failure,
        ["failure"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "corrupt tar -> quarantine", unpack_tar, report_landing_failure,
        ["failure"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "corrupt tar.gz -> quarantine", decompress_tar_gz, report_landing_failure,
        ["failure"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "corrupt tgz -> quarantine", decompress_tgz, report_landing_failure,
        ["failure"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "corrupt gz plain -> quarantine", decompress_gz_plain,
        report_landing_failure, ["failure"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "landing key -> raw bucket", build_landing_key, land_object,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "raw bucket -> route kind", land_object, route_by_kind,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "image -> commit item", route_by_kind, item_metadata,
        ["unmatched"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "label -> build commit body", route_by_kind, build_commit_label_body,
        ["is_label"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "build body -> commit label", build_commit_label_body, commit_label,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "parquet -> build commit body", route_by_kind, build_commit_parquet_body,
        ["is_parquet"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "build body -> commit parquet", build_commit_parquet_body, commit_parquet,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "commit item -> batch", item_metadata, merge_batch,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "batch -> envelope head", merge_batch, wrap_head,
        ["merged"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "envelope head -> envelope tail", wrap_head, wrap_tail,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "envelope tail -> commit", wrap_tail, commit_metadata,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "landing failures -> quarantine", land_object, report_landing_failure,
        ["failure"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "item failures -> quarantine", item_metadata, report_landing_failure,
        ["failure"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "reported landing failure -> quarantine", report_landing_failure,
        landing_quarantine, ["Original"], "PROCESSOR", "OUTPUT_PORT", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "batch failures -> quarantine", merge_batch, landing_quarantine,
        ["failure"], "PROCESSOR", "OUTPUT_PORT", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "envelope head failures -> quarantine", wrap_head, landing_quarantine,
        ["failure"], "PROCESSOR", "OUTPUT_PORT", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "envelope tail failures -> quarantine", wrap_tail, landing_quarantine,
        ["failure"], "PROCESSOR", "OUTPUT_PORT", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "commit failures -> quarantine", commit_metadata, landing_quarantine,
        ["Failure", "No Retry", "Retry"], "PROCESSOR", "OUTPUT_PORT", landing_id, landing_id
    )
    ensure_connection(
        api, ingestion_id, "Pull sources -> landing", s3_output, landing_input, [],
        "OUTPUT_PORT", "INPUT_PORT", s3_id, landing_id
    )

    # Bốn output port "quarantine" (S3/HTTP/Local/Landing) nhận flowfile lỗi
    # nhưng trước đây không nối đi đâu — NiFi coi port không có outgoing
    # connection là Invalid, và item lỗi kẹt vĩnh viễn trong queue của port.
    # Gộp cả bốn vào một processor duy nhất ghi xuống quarantine/<run_id>/ trên
    # raw bucket, đúng bố cục ARCHITECTURE.md §3 — "quarantine/<run_id>/ file
    # lỗi, giữ để điều tra". run_id lấy từ ${filename}-${uuid} cho tới khi có
    # attribute batch/run thật hơn.
    #
    # Controller service riêng, không dùng chung `landing_credentials`: service
    # đó được tạo BÊN TRONG group landing_id nên chỉ landing_id và con cháu nó
    # nhìn thấy — ingestion_id (cha) không resolve được ID của nó, PUT sẽ báo
    # "Property references a Controller Service that does not exist".
    ingestion_credentials = ensure_controller_service(
        api,
        ingestion_id,
        "Object Store Credentials (quarantine)",
        {
            "Access Key ID": s3_access_key,
            "Secret Access Key": s3_secret_key,
            "Use Default Credentials": "false",
            "Use Anonymous Credentials": "false",
        },
    )
    enable_controller_service(api, ingestion_credentials)
    quarantine_writer = ensure_processor(
        api,
        ingestion_id,
        "Write quarantined items to raw bucket",
        "org.apache.nifi.processors.aws.s3.PutS3Object",
        "nifi-aws-nar",
        {
            "Bucket": s3_bucket,
            "Object Key": (
                raw_root + "quarantine/dt=${now():format('yyyy-MM-dd')}"
                "/${uuid}.${filename:substringAfterLast('.'):toLower()}"
            ),
            "Region": "us-east-1",
            "AWS Credentials Provider Service": ingestion_credentials,
            "Endpoint Override URL": s3_endpoint,
            "Use Path Style Access": "true",
            "Use Chunked Encoding": "false",
        },
        ["success", "failure"],
        PIPELINE_SCHEDULING_PERIOD,
        1400.0,
        700.0,
    )
    ensure_connection(
        api, ingestion_id, "Pull quarantine -> raw bucket", s3_quarantine, quarantine_writer, [],
        "OUTPUT_PORT", "PROCESSOR", s3_id, ingestion_id
    )
    ensure_connection(
        api, ingestion_id, "Landing quarantine -> raw bucket", landing_quarantine, quarantine_writer, [],
        "OUTPUT_PORT", "PROCESSOR", landing_id, ingestion_id
    )

    # Sau mọi ensure_connection, trước mọi start: xoá cạnh của lần bootstrap
    # trước mà thiết kế hiện tại không còn khai.
    prune_connections(api, s3_id)
    prune_connections(api, landing_id)
    prune_connections(api, ingestion_id)

    start_process_group(api, landing_id)
    # dataset.id/source.system tới từ claim response theo từng item (xem "Read
    # work attributes"), không phải config tĩnh — an toàn để tự chạy ngay sau
    # bootstrap. Trước đây group này bị bỏ STOPPED, khiến nguồn đăng ký qua
    # POST /v1/datasets/{id}/sources "kẹt" ở 0% cho tới khi ai đó start tay.
    start_process_group(api, s3_id)
    start_processor(api, quarantine_writer)
    # Processor MỚI được ensure_processor() tạo luôn ở trạng thái STOPPED cá
    # nhân (xem ensure_processor, POST tạo mới không set state) — start
    # process group không ép được các processor đã stopped riêng lẻ chạy lại
    # nếu chúng được tạo SAU lần group đã RUNNING từ trước. Xác nhận bằng
    # test thật: "Build commit-label request body" và "Build commit-parquet
    # request body" kẹt STOPPED, làm nghẽn toàn bộ nhánh nhãn/parquet dù group
    # báo RUNNING. Start tường minh từng processor mới thêm sau này ở đây,
    # đừng dựa vào start_process_group một mình.
    start_processor(api, build_commit_label_body)
    start_processor(api, build_commit_parquet_body)
    logger.info(
        "NiFi ingestion scaffold is ready",
        extra={
            "root_group_id": ingestion_id,
            "s3_group_id": s3_id,
            "landing_group_id": landing_id,
            "s3_claim_processor_id": claim_work,
        },
    )


def positive_integer(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError(f"value must be positive: value={value!r}")
    return parsed


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create the Dataset Hub NiFi ingestion scaffold")
    parser.add_argument("--url", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--s3-access-key", required=True)
    parser.add_argument("--s3-secret-key", required=True)
    parser.add_argument("--s3-bucket", required=True)
    parser.add_argument("--s3-key-prefix", default="")
    parser.add_argument("--s3-endpoint", required=True)
    parser.add_argument("--internal-service-key", required=True)
    parser.add_argument("--api-key", required=True)
    parser.add_argument("--max-attempts", type=positive_integer, required=True)
    return parser.parse_args()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    arguments = parse_arguments()
    api = NifiApiConnector(
        arguments.url,
        arguments.username,
        arguments.password,
        arguments.max_attempts,
    )
    api.authenticate()
    bootstrap(
        api,
        arguments.s3_access_key,
        arguments.s3_secret_key,
        arguments.s3_bucket,
        arguments.s3_key_prefix,
        arguments.s3_endpoint,
        arguments.internal_service_key,
        arguments.api_key,
    )


if __name__ == "__main__":
    main()
