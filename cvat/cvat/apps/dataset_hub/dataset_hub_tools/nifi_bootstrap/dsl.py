import logging
import time
from collections.abc import Mapping

from .api import NifiApiConnector, component_id, entity_version, require_list, require_object

logger = logging.getLogger(__name__)

# Tên connection mà lần chạy này đã khai, theo group. `ensure_connection` tự ghi
# vào đây và `prune_connections` xoá mọi thứ không có trong đó.
#
# Cần vì `prune_process_group` KHÔNG phủ được trường hợp này: nó chỉ xoá
# connection dính tới processor bị loại bỏ. Một connection giữa hai processor
# VẪN CÒN nhưng không còn được thiết kế khai (vd bỏ self-loop retry để chuyển
# sang retry cấp processor) thì nằm lại vĩnh viễn — flowfile vẫn chảy qua nó,
# tức là bản sửa không bao giờ có hiệu lực trên cụm đã bootstrap trước đó.
_ENSURED_CONNECTIONS: dict[str, set[str]] = {}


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
