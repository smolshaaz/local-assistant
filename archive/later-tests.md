# Later controller regression cases

Recovered additions from September 27. These reference a newer controller and test harness.

## controller/test/flow.test.ts

```ts
test("screenshot regression: minimize Chrome then all windows retains action and app", async () => {
  const { a } = assistant();
  const runs: any[] = [];
  const turn = async (text: string) => a.turn({ text, source: "owner_typed", is_final: true, stable_prefix: false }, e => {
    if (e.type === "observe") a.resolveObservation(String(e.id), { windows: [
      { app: "Google Chrome", bundle_id: "com.google.Chrome", title: "YouTube", index: 1, minimized: false, tabs: ["YouTube"] },
      { app: "Google Chrome", bundle_id: "com.google.Chrome", title: "Docs", index: 2, minimized: false, tabs: ["Docs"] },
    ] });
    if (e.type === "decision") runs.push(e);
  });
  await turn("minimize chrome");
  await turn("all windows");
  assert.equal(runs[0].tool, "focus_window");
  assert.equal(runs[0].args.do, "minimize");
  assert.equal(runs[1].args.do, "minimize");
  assert.equal(runs[1].args.app, "chrome");
  assert.equal(runs[1].args.all, true);
});

test("screenshot regression: account correction keeps the site and never launches a fragment", async () => {
  const { a } = assistant();
  await say(a, "open youtube");
  await say(a, "yes");
  const correction = await say(a, "i wanted you to open it from the other user");
  assert.equal(correction.actions.length, 0);
  assert.match(correction.reply, /youtube/);
  assert.match(correction.reply, /profile.*account/);
  const explicit = await say(a, "open youtube in chrome but from other account");
  assert.equal(explicit.actions.length, 0);
  assert.doesNotMatch(explicit.reply, /Opened Google Chrome|can't find an app/);
});
```

## controller/test/decision.test.ts

```ts
test("window scope follow-ups never invent an action from unrelated or negated history", () => {
  for (const previousUserText of ["hello", "don't minimize chrome", "what does minimize mean"]) {
    const d = decide(ev("all windows"), confident, { ...ctx, previousUserText });
    assert.equal(d.outcome, "clarify");
  }
  assert.notEqual(decide(ev("don't open youtube in another account"), confident, ctx).outcome, "execute");
});
```

## controller/test/flow.test.ts

```ts
test("unsupported subject-first success claims are withheld from replies and deltas", async () => {
  const { a } = assistant();
  (a as any).bonsai.chat = async (_msgs: any, delta: any) => {
    delta("All windows are now focused.");
    return { text: "All windows are now focused.", finish_reason: "stop" };
  };
  const events: any[] = [];
  await a.turn({ text: "hello", source: "owner_typed", is_final: true, stable_prefix: false }, e => events.push(e));
  assert.equal(events.filter(e => e.type === "action").length, 0);
  assert.ok(events.some(e => e.type === "reply"));
  for (const e of events.filter(e => e.type === "delta" || e.type === "reply")) assert.doesNotMatch(e.text, /are now focused/);
});

test("ordinary back-and-forth sends the preceding user message and answer to the model", async () => {
  const { a } = assistant();
  const prompts: any[] = [];
  (a as any).bonsai.chat = async (messages: any) => {
    prompts.push(messages);
    return { text: "You said your preferred color is green.", finish_reason: "stop" };
  };
  await say(a, "my preferred color is green");
  await say(a, "what color did I just mention?");
  const last = prompts.at(-1);
  assert.ok(last.some((m: any) => m.role === "user" && m.content.includes("my preferred color is green")));
  assert.ok(last.some((m: any) => m.role === "assistant" && m.content.includes("preferred color is green")));
});
```

## controller/test/decision.test.ts

```ts
test("minimize app matches an exact alias even when its full name also matches", () => {
  const d = decide(ev("minimize chrome"), confident, { ...ctx, appNames: ["google chrome", "chrome"] });
  assert.equal(d.candidate?.tool, "focus_window");
  assert.equal(d.candidate?.args.do, "minimize");
});
```

