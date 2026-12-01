"""A disposable synthetic app for T58 browser checks. No live provider or personal store.

Run: uv run python tools/combined_file_fixture.py --port 8779
Stop with Ctrl+C; the temporary store is removed. Uses dev-only fixture transport.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import tempfile
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tests'))
from test_preview import passing_record, record  # noqa: E402
from support import adapter_for, answer_body, drain, make_binding, respond, transport  # noqa: E402

from chat_harness.api import create_app
from chat_harness.config import PreviewSettings
from chat_harness.controller import Controller
from chat_harness.storage.store import ConversationStore


async def run(port: int):
    with tempfile.TemporaryDirectory(prefix='chat-harness-combine-') as folder:
        root = Path(folder)
        with ConversationStore.open(root / 'synthetic.db', synthetic=True) as store:
            binding = make_binding('synthetic', execution={'max_output_tokens': 1024})
            replies = [
                'Synthetic first response.\n```html\n<!doctype html><html><body>\n<h1>Fixture pond</h1>\n<script>\n/* unfinished',
                'Synthetic continuation.\n```js\n comment */\nconst texture = "' + 'synthetic_' * 100 + '";\n</script></body></html>\n```\nEnd of explanation.',
            ]
            wire = transport(lambda _: respond(answer_body(replies.pop(0))))
            ctrl = Controller(store, {binding.name: binding}, make=lambda b: adapter_for(b, wire))
            cid = store.create_conversation(memory_enabled=False, web_mode='off').id
            for text in ('Write a synthetic HTML file.', 'Continue the file.'):
                turn = await ctrl.new_turn(cid, text, binding.name)
                try:
                    await drain(turn.dispatch())
                finally:
                    ctrl.release(turn)
            cfg = PreviewSettings(step0_record=str(record(root, passing_record())))
            app = create_app(ctrl, port=port, preview=cfg)  # fixture-only opt-in, not the user's config
            print(f'Synthetic app: http://127.0.0.1:{port} · conversation {cid}', flush=True)
            await uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning')).serve()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8779)
    asyncio.run(run(parser.parse_args().port))
