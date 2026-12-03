# Azure deployment (template only; not deployed or verified)

`main.bicep` deploys the API and UI images to an **existing, secured** Azure Container Apps
environment and grants the API's user-assigned identity AcrPull and Cognitive Services OpenAI
User. Nothing here was deployed or compiled during this project's verification: `az` and the
Bicep CLI were not available. Treat it as a reviewed starting point, not as evidence.

## Prerequisites (operator-owned)

- Resource group, VNet-integrated Container Apps environment, Azure Container Registry.
- Azure Database for PostgreSQL Flexible Server 16 with a dedicated database and user.
  No extension is required: P02 uses plain PostgreSQL.
- An Azure OpenAI account with a chat deployment. Use managed identity and omit
  `AZURE_OPENAI_API_KEY`. The adapter sends `max_completion_tokens`; confirm the deployed model
  accepts it.
- Rights to deploy Container Apps and create role assignments.

## Build and deploy (outline)

```sh
az acr build --registry "$ACR" --image "p02-api:$TAG" --file backend/Dockerfile backend
az acr build --registry "$ACR" --image "p02-ui:$TAG" --file frontend/Dockerfile frontend
az bicep build --file deploy/azure/main.bicep
az deployment group what-if --resource-group "$RG" --template-file deploy/azure/main.bicep \
  --parameters @/secure/p02.parameters.json
```

Keep the parameter file outside source control. `authKeys` is a JSON string mapping a random
32+ character key to a principal. `databaseUrl` must use `ssl=require` and a URL-encoded
password. The API is stateless apart from PostgreSQL, so it could run with more replicas, but
the in-process concurrency limit (`MAX_CONCURRENT_CALLS`) applies per replica and the template
pins one replica.

## Verification still required before any cloud claim

Health and readiness; one Azure invocation; usage in the returned record; a deliberate bad
deployment name (expected `configuration` or `authentication`); and OTLP trace export to your
collector. Set Azure OpenAI quota and spend alerts independently. The application's token budget
is not a billing control.
