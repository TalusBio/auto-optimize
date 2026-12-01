# Host tools

- Claude Code can dispatch a brief with Agent and relay answers with
  SendMessage when those tools are exposed. Use AskUserQuestion for choices.
- Codex can dispatch directly with `spawn_agent` and use `wait_agent` or
  worker messaging when the client exposes those tools. Use
  structured user input where available.
- With any host, dispatch only when allowed by the host and user. Otherwise
  perform setup, idea mining, each iteration, and document drafting directly
  from their generated briefs. For a required answer, ask in chat if needed,
  record it with the existing command, then use the continuation prompt if
  messaging is unavailable. Silence never grants approval.
- Worker model `inherit` uses the host default. Apply an explicit model
  where supported. Ask before substituting a different model, including when
  in-session execution would use a different model.
- Wait for delegated work using the host's bounded wait mechanism. If it
  lacks one, check the existing stage records and runner logs at bounded
  intervals. Confirm that the worker stopped before replacing it and leave a live
  runner to finish. Choose a writable search directory in the normal
  sandbox or obtain the host's ordinary, scoped approval for that directory.
