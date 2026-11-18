# Composition and state

How to build components that take new variants without growing flags, and where each kind of state belongs.

## The problem with boolean props

```tsx
function Composer({ isThread, isDMThread, isEditing, isForwarding, channelId, onSubmit }: Props) {
  return (
    <form>
      <Header />
      <Input />
      {isDMThread ? <AlsoSendToDM /> : isThread ? <AlsoSendToChannel id={channelId} /> : null}
      {isEditing ? <EditActions /> : isForwarding ? <ForwardActions /> : <DefaultActions />}
      <Footer onSubmit={onSubmit} />
    </form>
  )
}
```

Four booleans are sixteen combinations. Perhaps five are real; the rest are untested states the type system allows, and every new screen adds another flag and another nested conditional. Agents and people both make this worse over time, because adding a flag is always the smallest diff.

The fix has three moves: lift state into a provider, break the UI into parts that read from it, and write each variant as an explicit composition.

## Compound components

```tsx
type ComposerContextValue = {
  state: { input: string; attachments: Attachment[]; isSubmitting: boolean }
  actions: { update(fn: (s: ComposerState) => ComposerState): void; submit(): void }
  meta: { inputRef: React.RefObject<HTMLTextAreaElement | null> }
}

const ComposerContext = createContext<ComposerContextValue | null>(null)

function useComposer() {
  const ctx = use(ComposerContext)
  if (!ctx) throw new Error('Composer parts must be rendered inside a Composer provider')
  return ctx
}

function Frame({ children }: { children: React.ReactNode }) {
  const { actions } = useComposer()
  return <form onSubmit={(e) => { e.preventDefault(); actions.submit() }}>{children}</form>
}

function Input() {
  const { state, actions, meta } = useComposer()
  return (
    <textarea
      ref={meta.inputRef}
      value={state.input}
      onChange={(e) => actions.update((s) => ({ ...s, input: e.target.value }))}
    />
  )
}

function Submit() {
  const { state } = useComposer()
  return <button type="submit" disabled={state.isSubmitting}>Send</button>
}

export const Composer = { Frame, Input, Submit /* Header, Footer, Attachments, Formatting */ }
```

Each part reads shared state from context, not props. Consumers assemble exactly the parts they need, and there are no hidden conditionals. (On React 18, use `useContext` and `<ComposerContext.Provider value={...}>`.)

## The context interface: state, actions, meta

Define the context as a contract with three parts:

- `state`: the data the parts render
- `actions`: the functions that change it
- `meta`: refs and other non-reactive handles

The parts depend only on this interface. The provider is the only place that knows how state is managed, so the same UI works with different sources:

```tsx
// Local, short-lived state
function ForwardMessageProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState(initialState)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const forward = useForwardMessage()
  return (
    <ComposerContext value={{ state, actions: { update: setState, submit: forward }, meta: { inputRef } }}>
      {children}
    </ComposerContext>
  )
}

// State synced from a store or server
function ChannelProvider({ channelId, children }: { channelId: string; children: React.ReactNode }) {
  const { state, update, submit } = useChannelDraft(channelId)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  return (
    <ComposerContext value={{ state, actions: { update, submit }, meta: { inputRef } }}>
      {children}
    </ComposerContext>
  )
}
```

`Composer.Input` works under both because it never learns whether the draft lives in `useState`, a store, or a synced document.

## Lift state into the provider

State trapped inside a component cannot be reached by a sibling. The three usual workarounds are all wrong:

```tsx
// Wrong 1: an effect that copies state upward (extra renders, can drift)
<Composer onInputChange={setInput} />

// Wrong 2: reading state out through a ref at submit time (not reactive, breaks encapsulation)
<Composer stateRef={ref} />

// Wrong 3: passing everything down and back up through props
```

Lift it instead. What matters is the provider boundary, not visual nesting:

```tsx
function ForwardMessageDialog() {
  return (
    <ForwardMessageProvider>
      <Dialog>
        <Composer.Frame>
          <Composer.Input />
          <Composer.Footer><Composer.Formatting /></Composer.Footer>
        </Composer.Frame>
        <MessagePreview />   {/* outside the frame, reads state */}
        <DialogActions>
          <ForwardButton />  {/* outside the frame, calls actions.submit */}
        </DialogActions>
      </Dialog>
    </ForwardMessageProvider>
  )
}

function ForwardButton() {
  const { actions, state } = useComposer()
  return <button onClick={actions.submit} disabled={state.isSubmitting}>Forward</button>
}
```

## Explicit variants

```tsx
// Wrong: what does this render? You have to read the implementation.
<Composer isThread isEditing={false} channelId="abc" showAttachments showFormatting={false} />

// Right: the name says it, and the body shows it
<ThreadComposer channelId="abc" />
<EditMessageComposer messageId="xyz" />
<ForwardMessageComposer messageId="123" />
```

Each variant is a small component that states which provider it uses, which parts it includes and which actions are available. Variants share parts without sharing one monolithic parent. There are no boolean combinations to reason about and no impossible states.

When a variant differs only in appearance (size, tone, emphasis), a single enumerated prop is right: `variant="primary" | "secondary" | "danger"`. The warning is about booleans that switch behavior or structure.

## Children over render props

```tsx
// Wrong: three callback signatures to learn
<Composer renderHeader={() => <CustomHeader />} renderFooter={() => <Actions />} />

// Right
<Composer.Frame>
  <CustomHeader />
  <Composer.Input />
  <Composer.Footer><Actions /></Composer.Footer>
</Composer.Frame>
```

Keep a render prop when the parent must supply data to what it renders: `<List data={items} renderItem={({ item }) => <Row item={item} />} />`.

## Typed slots, not polymorphic children

A component that sometimes receives a string and sometimes elements has to guess how to wrap its children. Give text its own part: `<Button><ButtonIcon name="save" /><ButtonText>Save</ButtonText></Button>`. This is mandatory in React Native, where a bare string outside a text component crashes, and it is clearer on the web as well.

## React 19 notes

- `ref` is a regular prop on function components. `forwardRef` is not needed.
- `use(Context)` replaces `useContext(Context)` and may be called inside conditions and loops.
- `<Context value={...}>` replaces `<Context.Provider value={...}>`.

Skip all three on React 18.

## Component hygiene

- Colocate a component with its styles, tests and local hooks.
- Separate data fetching from presentation: a container fetches and handles loading and error; a presentational component takes data as props and is trivial to test and reuse.
- Split a component that passes about 200 lines or does two jobs.
- Wrap third-party UI primitives in your own module and import from there, so a library swap or a global tweak is one file.

## Where state lives

| Kind of state | Home | Notes |
|---|---|---|
| UI state of one component | `useState` | Open, hovered, current input text |
| Shared by two or three siblings | Lifted to the nearest common parent | |
| Shareable UI state | URL search params | Filters, sort, page, selected tab. Survives reload and can be linked |
| Remote data | Server-state cache | Never copy fetched data into `useState`; read it from the cache |
| Read often, written rarely | Context | Theme, locale, session. Every consumer re-renders on change, so do not put fast-changing values here |
| Complex client state across the app | A store with selectors | Subscribe to slices |
| Form state | The form library or uncontrolled inputs | Controlled inputs for everything re-render the form on each keystroke |

Rules that follow:

- **Minimal ground truth.** Store what the user chose and what is happening. Compute everything else in render. Store `pressed`, derive `scale`; store `selectedId`, derive `selectedItem`.
- **One owner.** If two pieces of state must always change together, they are one piece of state. If one can be computed from the other, delete it.
- **No prop drilling past three levels.** If intermediate components pass props they do not use, pass the child as `children` instead, or introduce a provider.
- **Split context by change rate.** A context that holds both a rarely changing object and a frequently changing value re-renders every consumer on the frequent change.

## Checklist

- [ ] No component has more than two behavior-switching boolean props
- [ ] Variants are named components composed from shared parts
- [ ] Parts read from a context shaped as state, actions, meta
- [ ] State needed outside a component's frame lives in the provider, not behind an effect or a ref
- [ ] `children` used for structure; render props only where data flows from parent to child
- [ ] Remote data is not duplicated into local state
- [ ] Shareable UI state is in the URL
- [ ] Nothing derivable is stored
