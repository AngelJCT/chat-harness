"""Web search and evidence (T7): routing, search, bounded fetch, extraction, passage selection.

Nothing here calls a model. The pipeline turns one routed message into dated
candidate passages; context packing (chat_harness.context) decides how many
fit the turn's evidence allowance.
"""
