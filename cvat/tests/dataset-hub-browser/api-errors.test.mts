import assert from 'node:assert/strict';
import test from 'node:test';
import { ApiError, errorHelp, responseErrorDetail, submittedJob } from '../../cvat-ui/src/components/dataset-hub/api/errors.ts';

test('API failures preserve causes and identify invalid fields without echoing request input', () => {
    const validation = JSON.stringify({ detail: [
        { loc: ['body', 'labels', 0], msg: 'String should have at least 1 character', input: 'private-input' },
        { loc: ['body', 'capacity'], msg: 'Input should be greater than 0', input: -1 },
    ] });
    const detail = responseErrorDetail(validation, 'Unprocessable Entity');
    assert.match(detail, /body.labels.0: String should have at least 1 character/);
    assert.match(detail, /body.capacity: Input should be greater than 0/);
    assert.doesNotMatch(detail, /private-input/);
    assert.equal(responseErrorDetail('{"password":["Too short"],"non_field_errors":["Account inactive"]}', ''),
        'password: Too short\nnon_field_errors: Account inactive');
    assert.equal(responseErrorDetail('{"detail":"Dataset is busy"}', ''), 'Dataset is busy');
    assert.equal(responseErrorDetail('upstream unavailable', ''), 'upstream unavailable');
    assert.equal(responseErrorDetail('', 'Bad Gateway'), 'Bad Gateway');
    const cloudflare = '<!DOCTYPE html>\n<html class="no-js" lang="en-US"><head><title>vts-ai.space | 524: A timeout occurred</title>'
        + '<link rel="stylesheet" href="/cdn-cgi/styles/main.css" /></head><body><div id="cf-wrapper">…</div></body></html>';
    assert.equal(responseErrorDetail(cloudflare, ''), 'vts-ai.space | 524: A timeout occurred');
    const timeout = new ApiError(524, responseErrorDetail(cloudflare, ''));
    assert.match(timeout.message, /không phản hồi kịp/);
    assert.doesNotMatch(timeout.message, /DOCTYPE|cf-wrapper/);
});

test('upstream CVAT permissions are distinct from the current Hub login and keep diagnostics', () => {
    const cause = 'CVAT DELETE tasks/431: status=403, response={"detail":"You do not have permission"}';
    const error = new ApiError(502, cause);
    assert.equal(error.status, 502);
    assert.equal(error.detail, cause);
    assert.match(error.message, /CVAT từ chối quyền/);
    assert.match(error.message, /Admin Hub/);
    assert.match(error.message, /HTTP 502/);
    assert.match(error.message, /tasks\/431/);
    assert.match(errorHelp('CVAT POST tasks: status=401', 502).action, /CVAT_ACCESS_TOKEN/);
    assert.doesNotMatch(errorHelp('CVAT POST tasks: status=401', 502).title, /Phiên đăng nhập/);
    assert.match(errorHelp('CSRF Failed: CSRF cookie not set.', 403).action, /Tải lại trang/);
    assert.match(errorHelp('Team or quota changed. Reload before allocating jobs.', 409).title, /đã thay đổi/);
});

test('durable provisioning failures explain page identity and retain partial-task safety', () => {
    const duplicate = 'Bước: Chia ảnh\nConflictError: Cannot assign documents with identical page content: content_sha256=abc';
    assert.match(errorHelp(duplicate, null).action, /document_id\/page_index/);
    assert.match(errorHelp('CVAT request abc did not finish within 600s', null).action, /Requests/);
    assert.match(errorHelp('Document is already partially assigned', null).action, /Save/);
    assert.match(errorHelp('Specify non-empty label names', null).action, /Lớp nhãn/);
    assert.match(errorHelp('CVATAnnotationError: Reserved category KIE requires document_annotation.kind and key: annotation_id=25', null).action, /document_scope/);
    assert.match(errorHelp('Dataset is being updated or versioned', 409).action, /Phiên bản/);
    assert.match(errorHelp('Unrecognized upstream failure', 504).action, /vẫn đang xử lý/);
});

test('a job the annotator already submitted is told apart from other refusals', () => {
    const refused = (stage: string, state: string, status = 403) => new ApiError(status,
        `Annotators can prepare CVAT objects only while the job is in annotation: job_id=7, stage=${stage}, state=${state} Đường dẫn: /api/dataset-hub/v1/cvat/jobs/7/objects`);
    assert.equal(submittedJob(refused('validation', 'new')), 'review');
    assert.equal(submittedJob(refused('acceptance', 'in progress')), 'acceptance');
    assert.equal(submittedJob(refused('acceptance', 'completed')), 'accepted');
    assert.equal(submittedJob(refused('validation', 'new', 409)), null);
    assert.equal(submittedJob(new ApiError(403, 'Only the assigned annotator can prepare CVAT objects: job_id=7')), null);
    assert.equal(submittedJob(new Error('Network error')), null);
});
