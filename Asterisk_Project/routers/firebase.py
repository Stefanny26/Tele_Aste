import os

import firebase_admin
from fastapi import HTTPException
from firebase_admin import credentials, firestore, messaging

_FIELDS = {
    "type": "FIREBASE_TYPE",
    "project_id": "FIREBASE_PROJECT_ID",
    "private_key_id": "FIREBASE_PRIVATE_KEY_ID",
    "private_key": "FIREBASE_PRIVATE_KEY",
    "client_id": "FIREBASE_CLIENT_ID",
    "client_email": "FIREBASE_CLIENT_EMAIL",
    "auth_uri": "FIREBASE_AUTH_URI",
    "token_uri": "FIREBASE_TOKEN_URI",
    "auth_provider_x509_cert_url": "FIREBASE_AUTH_PROVIDER_X509_CERT_URL",
    "client_x509_cert_url": "FIREBASE_CLIENT_X509_CERT_URL",
}


def get_firebase_app() -> firebase_admin.App:
    try:
        return firebase_admin.get_app()
    except ValueError:
        pass
    missing = [env for env in _FIELDS.values() if not os.getenv(env)]
    if missing:
        raise HTTPException(status_code=503, detail="Firebase is not configured")
    info = {key: os.environ[env] for key, env in _FIELDS.items()}
    info["private_key"] = info["private_key"].replace("\\n", "\n")
    return firebase_admin.initialize_app(credentials.Certificate(info))


def find_admin_call_token(user_id: str) -> str | None:
    """Sync: busca en `usuarios` por ID de documento o campo uid y devuelve adminCall.token."""
    app = get_firebase_app()
    users = firestore.client(app=app).collection("usuarios")
    snapshot = users.document(user_id).get()
    if not snapshot.exists:
        matches = list(users.where("uid", "==", user_id).limit(1).stream())
        if not matches:
            return None
        snapshot = matches[0]
    admin_call = (snapshot.to_dict() or {}).get("adminCall")
    token = admin_call.get("token") if isinstance(admin_call, dict) else None
    return token or None


def send_incoming_call(
    token: str, caller_id: str, caller_name: str, room_id: str
) -> str:
    message = messaging.Message(
        token=token,
        data={
            "type": "INCOMING_CALL",
            "caller_id": caller_id,
            "caller_name": caller_name,
            "room_id": room_id,
        },
        android=messaging.AndroidConfig(priority="high"),
        apns=messaging.APNSConfig(
            headers={"apns-priority": "10"},
            payload=messaging.APNSPayload(
                aps=messaging.Aps(content_available=True)
            ),
        ),
    )
    return messaging.send(message, app=get_firebase_app())
