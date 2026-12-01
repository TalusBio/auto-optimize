# The main session, from step 2 to the end

Use `stages.py next $WORK` on entry, after each worker result, and after each
phase closes. For a mechanical `run` action, use `next --run`. Follow an
`agent` action using the generated brief and the dispatch rules in
`references/hosts.md`. For a required decision, ask the user and record
the answer before continuing.

- Run `autoopt.py setup $WORK` and dispatch its brief. Relay setup questions
  using `setup --answer` and its continuation instructions. Report defaults
  listed by `setup --done`. Dispatch `mine` for S1 once A0's profile exists.
  If the miner returns idea lines because it could not write its file, write
  them to the stage file and run `mine --done`.
- Once setup and S1 settle, check whether the machine is busy, then open a
  phase with `loop` and follow `references/step3-rounds.md`, *The loop*.
  Show round tables as they become available. Record user changes in
  `spec.md` or via `config --set` before applying them.
- To stop, use `loop --stop` if a phase is open. Let the active iteration
  settle, close the phase with `loop --done`, and follow the stop criterion
  and recorded `after.stop` choice. Run `end --reason <reason> --background`
  and wait for `end.log` to finish. Show `ended.md`, including the paired verdict.
- Follow steps 5 and 6 for shipping and cleanup. Show the complete document
  batch and use the digest the user approved for posting. A partial post
  can be retried with the same command, which skips completed posts.
- Relay skill-change notices from `stages.py next`. For Claude transcript
  accounting use `autoopt.py tokens $WORK` when requested.
