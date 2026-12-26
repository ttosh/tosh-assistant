# Web client

React and TypeScript chat client for Tosh Assistant. Signs in with Cognito (authorization code + PKCE) and streams the agent's reply.

```bash
cp .env.example .env.local   # then fill in your values
npm install
npm run dev                  # http://localhost:5173
```

The Cognito app client needs `http://localhost:5173/` as an allowed callback and sign-out URL.
