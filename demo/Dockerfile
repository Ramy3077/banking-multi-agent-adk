FROM caddy:2.8.4-alpine
COPY Caddyfile /etc/caddy/Caddyfile
COPY index.html app.js styles.css guardrails.html guardrails.js guardrails.css /srv/
COPY sessions /srv/sessions
COPY eval /srv/eval
COPY guardrails /srv/guardrails
