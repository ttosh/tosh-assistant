# Web client

React and TypeScript chat client for Tosh Assistant. Signs in with Cognito (authorization code + PKCE) sends the prompt to the agent's AgentCore Runtime with the user's access token, and shows the reply as Markdown.

```bash
cp .env.example .env.local   # then fill in your values
npm install
npm run dev                  # http://localhost:5173
```

The Cognito app client needs `http://localhost:5173/` as an allowed callback and sign-out URL.
