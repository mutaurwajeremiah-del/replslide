# LSP transcripts (P3-28)

`clangd_session.bin` and `pyright_session.bin` are server-to-client byte streams in the exact LSP wire format
(`Content-Length` framing + JSON-RPC). They were written by hand to mirror the shape of real clangd 18 and
Pyright messages (initialize result, `textDocument/publishDiagnostics` with severity, code, source and
multi-line messages, a Windows `file:///c%3A/...` URI and a non-BMP character). They were not captured from a
live server, because none is installed in the build sandbox. Replace them with real captures on the owner's PC if
you want byte-exact recordings.

`fake_lsp_server.py` is a stdlib-only stdio server used to test the client end to end.
