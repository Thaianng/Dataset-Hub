# Test patterns (JavaScript and TypeScript)

Worked shapes for common tests. The examples use the `describe` / `it` / `expect` API shared by Vitest and Jest; where the two differ, the mock helper is `vi` in Vitest and `jest` in Jest. The principles carry to any language; use the project's own framework.

## Arrange, act, assert

```ts
it('marks a task overdue once its deadline has passed', () => {
  // Arrange
  const task = makeTask({ deadline: new Date('2025-01-01T00:00:00Z') });

  // Act
  const result = checkOverdue(task, new Date('2025-01-02T00:00:00Z'));

  // Assert
  expect(result.isOverdue).toBe(true);
});
```

Pass the current time in as an argument, as above, and the test needs no clock mocking at all.

## Names that read as a spec

```ts
describe('completeTask', () => {
  it('sets status to completed and records the time', async () => {});
  it('throws NotFoundError for an unknown id', async () => {});
  it('leaves an already completed task unchanged', async () => {});
});
```

When one fails, the runner prints a sentence that says what broke.

## Table-driven cases

Use a table when the same behavior is checked over many inputs. Each row should still be nameable.

```ts
it.each([
  ['', false],
  ['a', true],
  ['a'.repeat(200), true],
  ['a'.repeat(201), false],
])('isValidTitle(%j) is %s', (title, expected) => {
  expect(isValidTitle(title)).toBe(expected);
});
```

Note the boundary pair: exactly at the limit and one past it.

## A fake instead of a mock

A fake is a small working implementation. Tests written against it assert on state, so they survive refactoring.

```ts
class InMemoryTaskRepo {
  #rows = new Map();
  async insert(task) { this.#rows.set(task.id, task); return task; }
  async find(id) { return this.#rows.get(id) ?? null; }
  async all() { return [...this.#rows.values()]; }
}

it('stores a created task', async () => {
  const repo = new InMemoryTaskRepo();
  const service = new TaskService(repo);

  const task = await service.create({ title: 'Write report' });

  expect(await repo.find(task.id)).toMatchObject({ title: 'Write report', status: 'pending' });
});
```

Compare with the interaction version, `expect(repo.insert).toHaveBeenCalledWith(...)`, which passes even if `insert` is called with the right arguments and the service then returns the wrong thing.

## When a mock is the right tool

For a side effect that leaves the process and has no state to read back, verifying the call is the behavior.

```ts
it('emails the assignee when a task is completed', async () => {
  const mailer = { send: vi.fn().mockResolvedValue(undefined) };
  const service = new TaskService(new InMemoryTaskRepo(), mailer);
  const task = await service.create({ title: 'Ship', assignee: 'lan@example.com' });

  await service.complete(task.id);

  expect(mailer.send).toHaveBeenCalledTimes(1);
  expect(mailer.send).toHaveBeenCalledWith(expect.objectContaining({ to: 'lan@example.com' }));
});
```

Assert on the arguments that matter, not on the whole payload, so unrelated additions do not break the test.

## Time

Fake the clock only when the code reads it itself and cannot take it as a parameter.

```ts
beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(new Date('2025-03-01T12:00:00Z')); });
afterEach(() => { vi.useRealTimers(); });

it('expires a session after 30 minutes of inactivity', () => {
  const session = startSession();
  vi.advanceTimersByTime(30 * 60 * 1000 + 1);
  expect(session.isExpired()).toBe(true);
});
```

Restore real timers in `afterEach`, or the fake clock leaks into later tests and produces order-dependent failures.

## Errors and async

```ts
expect(() => parseAmount('abc')).toThrow(ValidationError);
await expect(fetchUser('missing')).rejects.toThrow('not found');
await expect(fetchUser('u1')).resolves.toMatchObject({ id: 'u1' });
```

The `await` in front of `expect(...).rejects` is required. Without it the test ends before the assertion runs and passes regardless.

## Assertion choice

| Use | For |
|---|---|
| `toBe` | Primitives and identity |
| `toEqual` | Deep equality of objects and arrays |
| `toStrictEqual` | Deep equality that also distinguishes `undefined` properties and types |
| `toMatchObject` | The fields that matter, ignoring the rest |
| `toBeCloseTo(0.3, 5)` | Floating point |
| `toHaveLength`, `toContain` | Collections |

Avoid `toBeTruthy`, `toBeDefined` and bare `toThrow()` when a specific value or error type is known.

## Component test

Query by role and accessible name, the same way assistive technology and users find things. If an element cannot be found by role, that is often an accessibility defect worth reporting.

```tsx
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

it('submits the entered title', async () => {
  const user = userEvent.setup();
  const onSubmit = vi.fn();
  render(<TaskForm onSubmit={onSubmit} />);

  await user.type(screen.getByRole('textbox', { name: /title/i }), 'New task');
  await user.click(screen.getByRole('button', { name: /create/i }));

  expect(onSubmit).toHaveBeenCalledWith({ title: 'New task' });
});

it('shows a validation message for an empty title', async () => {
  const user = userEvent.setup();
  render(<TaskForm onSubmit={vi.fn()} />);

  await user.click(screen.getByRole('button', { name: /create/i }));

  expect(await screen.findByText(/title is required/i)).toBeInTheDocument();
});
```

`findBy*` queries wait for the element to appear; use them for anything that renders after an async step instead of adding a delay. `toBeInTheDocument` comes from `@testing-library/jest-dom`.

## HTTP API test

Exercise the route through the real app object with a test database, and cover the status codes a client can meet.

```ts
import request from 'supertest';
import { app } from '../src/app';

describe('POST /api/tasks', () => {
  it('creates a task and returns 201', async () => {
    const res = await request(app)
      .post('/api/tasks')
      .set('Authorization', `Bearer ${testToken}`)
      .send({ title: 'Test task' })
      .expect(201);

    expect(res.body).toMatchObject({ id: expect.any(String), title: 'Test task', status: 'pending' });
  });

  it('returns 422 with a validation code for an empty title', async () => {
    const res = await request(app)
      .post('/api/tasks')
      .set('Authorization', `Bearer ${testToken}`)
      .send({ title: '' })
      .expect(422);

    expect(res.body.error.code).toBe('VALIDATION_ERROR');
  });

  it('returns 401 without credentials', async () => {
    await request(app).post('/api/tasks').send({ title: 'Test' }).expect(401);
  });

  it('returns 403 when the task belongs to another user', async () => {
    await request(app)
      .patch(`/api/tasks/${otherUsersTaskId}`)
      .set('Authorization', `Bearer ${testToken}`)
      .send({ title: 'Mine now' })
      .expect(403);
  });
});
```

The unauthenticated and wrong-owner cases are the ones most often missing, and the ones whose absence becomes a security bug.

## Isolation

- Create the data a test needs inside the test or its `beforeEach`; remove it in `afterEach`. Never rely on rows left by another test.
- Avoid module-level mutable state in test files. If the code under test has it, reset it between tests.
- A test that passes alone and fails in the suite, or the reverse, has an isolation problem; run in random order to surface these early.

## Anti-patterns

| Anti-pattern | What goes wrong | Instead |
|---|---|---|
| Asserting on internal calls | Breaks on refactor, passes on wrong output | Assert on returned values and observable state |
| Mocking your own modules | Tests pass while the integration is broken | Mock only at the process boundary; use fakes |
| Asserting what the mock returns | Tests the mock library | Assert on what the code added or changed |
| Snapshot of a large tree | Nobody reads the diff; regenerated on failure | Assert the few values that matter |
| Shared mutable fixtures | Order-dependent failures | Build data per test |
| One test for many behaviors | First failure hides the rest; name says nothing | One concept per test |
| `toBeTruthy` on a known value | Misses wrong-but-truthy results | Assert the exact value |
| Missing `await` | Passes before checking anything | Await every promise and async assertion |
| Permanent `skip` | Dead code that looks like coverage | Fix it or delete it |
| Testing the framework | Effort spent on someone else's code | Test your use of it |
