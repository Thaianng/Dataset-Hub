# Dataset Hub Keycloak login theme

The theme targets Keycloak 26.3.3 and inherits `keycloak.v2`. It styles every login flow, including password reset, required password update, expired sessions, and validation errors.

Build the provider archive:

```bash
./infra/keycloak-theme/build-theme.sh
```

The provided Dockerfile builds a standalone Keycloak 26.3.3 image. For the current Bitnami deployment, copy `theme/dataset-hub` into `/opt/bitnami/keycloak/themes/dataset-hub` or mount that directory read-only. Restart every Keycloak replica, then select `dataset-hub` as the realm login theme.

The Admin REST API can select an installed theme but cannot upload theme files. Do not set `loginTheme=dataset-hub` before all replicas contain the theme, because requests routed to a replica without it will render an error page.
