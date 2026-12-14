# Questions to answer before any code is written

Request: "Make links better and track stuff."

The agents will not guess these, because a wrong guess would build the wrong thing:

1. **goal**: The request uses open words (better, stuff). Which outcome matters most: speed, reliability, new features, or analytics?
2. **success**: What result would count as done (for example: redirect p99 under 50 ms, or clicks broken down by country)?
3. **tracking**: What should be tracked, and may it include personal data?

Run again with a clearer requirement, for example:
`python -m agentic_sdlc run -r "Enhance the existing URL shortener: add a max_clicks limit per link; once reached, redirects return 410 and analytics report remaining clicks."`
