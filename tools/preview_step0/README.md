# tools/preview_step0: T51a's Step 0

This tool checks in a browser that the HTML-block preview stays isolated
(docs/tickets/T51.md, "Step 0 again, for the revised design"; DECISIONS D57).
It drives the installed Google Chrome over its debugging port and writes a
record that says, line by line, whether each check held.

## The one command

From the repository root:

    uv run python tools/preview_step0/run.py            # a dry run: the record stays in the work folder
    uv run python tools/preview_step0/run.py --record   # also copies the record to measurements/

`--work DIR` names the work folder, which must be new or empty. Without it the
tool makes a new temporary folder. The tool prints the record's path and each
line's verdict. It exits 0 only when no line failed and no case errored.

## What it starts

It will not start if any of these ports is already in use. It stops
everything it started when it finishes or is interrupted.

- `observer.py`: listeners on 127.0.0.1, TCP 18901 to 18999 and UDP 18903.
  It writes one JSON line per connection, request and datagram.
- `harness.py`: the real app on a synthetic store, on 127.0.0.1:8791. A
  stand-in for llama-server (the test suite's synthetic one) runs on 18080
  and answers with `fixture.ANSWER`. The tool switches the two preview routes
  on in its own copy of the app only. It writes its own config into the work
  folder. A wrapper in this process answers `?step0=as-written` and
  `?step0=no-policy` on the preview path. Those are the controls, and they
  are never in `create_app`.
- `driver.mjs` (Node 22, no package): Chrome, with its debugging port on
  9333. It uses a new empty profile inside the work folder, never the
  person's own profile, and is started with
  `--disable-backgrounding-occluded-windows`.

`fixture.py` holds the synthetic answer and the table of its blocks.

## Where the record goes

Without `--record`, the record is `<work>/record.json`. With `--record`, it is
copied to `measurements/<date>-t51a-step0-chrome-<major>.json`, with `-2`,
`-3` and so on added when that name exists. No file is ever overwritten. A run
where any case errored keeps its record in the work folder, even with
`--record`. Nobody edits a record after it is written.

## What the observer can and cannot see

It sees only what reaches its own loopback ports: connections (including
those with nothing sent on them), HTTP requests and STUN datagrams. It is not
a capture of all traffic. It cannot see a name lookup (so `dns-prefetch`
stays "not seen"), a TLS handshake, or anything sent to another address.
"Nothing reached a destination" means nothing reached these ports.
