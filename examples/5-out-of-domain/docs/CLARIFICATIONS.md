# Questions to answer before any code is written

Request: "Build a todo list REST API with users and due dates."

The agents will not guess these, because a wrong guess would build the wrong thing:

1. **domain**: Offline mode only knows how to build a URL shortener. Should this run use a real model (--llm claude), or is a URL shortener what you need?

Run again with a clearer requirement, for example:
`python -m agentic_sdlc run -r "Enhance the existing URL shortener: add a max_clicks limit per link; once reached, redirects return 410 and analytics report remaining clicks."`
