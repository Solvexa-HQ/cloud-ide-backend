from fastapi import FastAPI


def configure_swagger(app: FastAPI) -> None:
    app.swagger_ui_parameters = {
        **(app.swagger_ui_parameters or {}),
        "persistAuthorization": True,
    }
    default_openapi = app.openapi

    def openapi_with_bearer() -> dict:
        if app.openapi_schema is not None:
            return app.openapi_schema

        schema = default_openapi()
        schemes = schema.setdefault("components", {}).setdefault("securitySchemes", {})
        schemes["SupabaseBearer"] = {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
        }

        for path, method in (
            ("/api/jobs", "post"),
            ("/api/jobs/{job_id}", "get"),
            ("/api/execute", "post"),
        ):
            operation = schema["paths"][path][method]
            operation["security"] = [{"SupabaseBearer": []}]
            # Swagger sends Authorization through the security scheme.
            operation["parameters"] = [
                parameter
                for parameter in operation.get("parameters", [])
                if (parameter["in"], parameter["name"].lower())
                != ("header", "authorization")
            ]

        return schema

    app.openapi = openapi_with_bearer
