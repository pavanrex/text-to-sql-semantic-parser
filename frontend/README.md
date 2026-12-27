# Query Studio

React, TypeScript, Vite and Tailwind CSS provide the client for the local Text-to-SQL API. Start the [backend and Ollama](../README.md#start-ollama-and-fastapi) before running live queries.

From this directory with Node.js 24 and npm, run the following.

```powershell
npm ci
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open [the workspace](http://127.0.0.1:5173/). The API defaults to `http://127.0.0.1:8000`. Set the public `VITE_API_BASE_URL` before starting Vite or building to use a different API.

```powershell
npm run lint
npm run build
npm test
```

Tests use mocked HTTP responses. Windows defaults to installed Edge. For a separate Chromium install or other platforms, see the [frontend guide](../docs/FRONTEND.md#automated-checks).
