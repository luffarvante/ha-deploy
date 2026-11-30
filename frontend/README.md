# HA Deploy frontend

Elm 0.19.1 `Browser.element` UI. The compiled artifact is committed at
`../ha_deploy/rootfs/app/web/main.js`; the runtime image contains neither Elm nor
Node.

Build from this directory:

```bash
elm make src/Main.elm --optimize --output=../ha_deploy/rootfs/app/web/main.js
```

The Elm compiler is the frontend type check. Backend route tests cover the JSON
contract.

Layout:

- `src/Types.elm` — server sum types and their fields
- `src/Api.elm` — JSON decoders and HTTP calls
- `src/View.elm` — UI model, messages, and views
- `src/Main.elm` — `Browser.element` wiring and update logic
