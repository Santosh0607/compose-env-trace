# Contributing

Start with a trace that is wrong or a real unsupported Compose shape. Provide the smallest **invented** example and what the official Compose config renderer does with it. Never upload your actual env files, credentials, Docker context or output containing real values. Use an existing issue where possible.

Run `python -B -m unittest -v` before proposing a change. Keep unsupported cases explicit: do not guess which source won. A new syntax feature should come with an example, its negative control, and source-line expectations. If AI assisted a patch, describe what was checked. No claim of affiliation with Docker or the Compose project.
