import hmac
import hashlib
import json
import os
import re
import secrets
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import sys
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse


IS_RENDER = os.environ.get("RENDER", "").lower() == "true"
HOST = os.environ.get("LOCAL_APP_HOST", "0.0.0.0" if IS_RENDER else "127.0.0.1")
PORT = int(os.environ.get("LOCAL_APP_PORT", os.environ.get("PORT", "8765")))
USERNAME = os.environ.get("LOCAL_APP_USERNAME", "demo")
PASSWORD = os.environ.get("LOCAL_APP_PASSWORD", "demo")
SECURE_COOKIE = os.environ.get("LOCAL_APP_SECURE_COOKIE", "").lower() == "true"
SESSION_COOKIE = "local_endpoint_session"
SESSIONS = {}
SOURCE_DIR = Path(__file__).resolve().parent
BUNDLE_DIR = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else SOURCE_DIR
APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else SOURCE_DIR
INDEX = BUNDLE_DIR / "index.html"
CONFIG_FILE = APP_DIR / "endpoints.json"
USERS_FILE = APP_DIR / "users.json"

if getattr(sys, "frozen", False) and not CONFIG_FILE.exists():
    bundled_config = BUNDLE_DIR / "endpoints.json"
    if bundled_config.exists():
        CONFIG_FILE.write_bytes(bundled_config.read_bytes())
MAX_BODY_SIZE = 64 * 1024
MAX_UPSTREAM_SIZE = 10 * 1024 * 1024
MAX_DOCUMENT_SIZE = 25 * 1024 * 1024
REGISTERED_DOCUMENTS_PATH = "/api/integrations/registered-documents"
CLIENT_DOCUMENT_PATH = "/api/integrations/client-document"
PAYMENT_CONFIRMATION_PATH = "/api/integrations/payment-confirmation"
PAYMENT_CONFIRMATION_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36"
)
ALLOWED_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}
RESERVED_PATHS = {
    "/api/login",
    "/api/logout",
    "/api/session",
    "/api/endpoints",
    "/api/config-revision",
    "/api/admin/endpoints",
    "/api/admin/users",
    REGISTERED_DOCUMENTS_PATH,
    CLIENT_DOCUMENT_PATH,
    PAYMENT_CONFIRMATION_PATH,
}
HEADER_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
CONFIG_LOCK = threading.RLock()
USERS_LOCK = threading.RLock()
SESSION_LOCK = threading.RLock()
PASSWORD_ITERATIONS = 300000
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]{3,32}$")

if IS_RENDER and (
    not USERNAME_PATTERN.fullmatch(USERNAME)
    or USERNAME.casefold() == "demo"
    or PASSWORD == "demo"
    or len(PASSWORD) < 12
):
    raise RuntimeError(
        "Render requires a non-demo admin username and a password of at least 12 characters"
    )

DEFAULT_ENDPOINTS = [
    {
        "name": "Health check",
        "method": "GET",
        "path": "/api/health",
        "expectedName": "Service is healthy",
        "requiredHeaders": [],
        "expectedStatus": 200,
        "expectedBody": {"status": "ok", "service": "local-endpoint-app"},
    },
    {
        "name": "List sample items",
        "method": "GET",
        "path": "/api/items",
        "expectedName": "Two sample items returned",
        "requiredHeaders": [],
        "expectedStatus": 200,
        "expectedBody": {
            "items": [
                {"id": 1, "name": "Sample item", "available": True},
                {"id": 2, "name": "Another item", "available": False},
            ]
        },
    },
    {
        "name": "Echo request",
        "method": "POST",
        "path": "/api/echo",
        "expectedName": "Request body echoed",
        "requiredHeaders": [],
        "expectedStatus": 200,
        "expectedBody": {"received": {"message": "Hello from Endpoint Lab"}},
    },
]


def validate_endpoints(endpoints):
    if not isinstance(endpoints, list) or len(endpoints) > 100:
        raise ValueError("Endpoints must be a list of no more than 100 entries")
    seen_routes = set()
    seen_names = set()
    clean = []
    for endpoint in endpoints:
        if not isinstance(endpoint, dict):
            raise ValueError("Each endpoint must be an object")
        name = endpoint.get("name")
        method = endpoint.get("method")
        path = endpoint.get("path")
        expected_name = endpoint.get("expectedName")
        headers = endpoint.get("requiredHeaders")
        status = endpoint.get("expectedStatus")
        body = endpoint.get("expectedBody")
        if not isinstance(name, str) or not name.strip() or len(name) > 100:
            raise ValueError("Each endpoint needs a name of 1 to 100 characters")
        if not isinstance(expected_name, str) or not expected_name.strip() or len(expected_name) > 100:
            raise ValueError("Each endpoint needs an expected result name of 1 to 100 characters")
        if method not in ALLOWED_METHODS:
            raise ValueError("Endpoint method must be GET, POST, PUT, PATCH, or DELETE")
        if (not isinstance(path, str) or not path.startswith("/api/")
                or path in RESERVED_PATHS or "//" in path or ".." in path
                or path.startswith("/api/admin/")
                or len(path) > 200 or "?" in path or "#" in path):
            raise ValueError("Endpoint path must be a non-reserved /api/... path")
        route_key = (method, path)
        if route_key in seen_routes:
            raise ValueError("Each method and path combination must be unique")
        if name.casefold() in seen_names:
            raise ValueError("Endpoint names must be unique")
        if isinstance(headers, dict):
            headers = list(headers)
        if not isinstance(headers, list) or len(headers) > 30:
            raise ValueError("Required headers must be a list with up to 30 names")
        if (any(not isinstance(header_name, str) or not HEADER_NAME.fullmatch(header_name)
                for header_name in headers)
                or len({header_name.casefold() for header_name in headers}) != len(headers)):
            raise ValueError("Required header names must be valid and unique")
        if not isinstance(status, int) or isinstance(status, bool) or not 200 <= status <= 599:
            raise ValueError("Expected status must be an HTTP status from 200 to 599")
        try:
            encoded_body = json.dumps(body).encode("utf-8")
        except (TypeError, ValueError):
            raise ValueError("Expected response must be valid JSON")
        if len(encoded_body) > MAX_BODY_SIZE:
            raise ValueError("Expected response must be smaller than 64 KB")
        seen_routes.add(route_key)
        seen_names.add(name.casefold())
        clean.append({
            "name": name.strip(),
            "method": method,
            "path": path,
            "expectedName": expected_name.strip(),
            "requiredHeaders": headers,
            "expectedStatus": status,
            "expectedBody": body,
        })
    return clean


def load_endpoints():
    if not CONFIG_FILE.exists():
        return validate_endpoints(DEFAULT_ENDPOINTS)
    with CONFIG_FILE.open("r", encoding="utf-8") as config_file:
        return validate_endpoints(json.load(config_file))


def save_endpoints(endpoints):
    clean = validate_endpoints(endpoints)
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_path = tempfile.mkstemp(prefix="endpoints-", suffix=".tmp", dir=str(CONFIG_FILE.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as config_file:
            json.dump(clean, config_file, indent=2)
            config_file.write("\n")
        os.replace(temp_path, str(CONFIG_FILE))
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)
    return clean


def load_users():
    if not USERS_FILE.exists():
        return []
    with USERS_FILE.open("r", encoding="utf-8") as users_file:
        users = json.load(users_file)
    if not isinstance(users, list) or len(users) > 100:
        raise ValueError("User account file must contain at most 100 users")
    seen = set()
    for user in users:
        if not isinstance(user, dict):
            raise ValueError("User account file contains an invalid entry")
        username = user.get("username")
        salt = user.get("salt")
        password_hash = user.get("passwordHash")
        if (not isinstance(username, str) or not USERNAME_PATTERN.fullmatch(username)
                or username.casefold() == USERNAME.casefold()
                or username.casefold() in seen
                or not isinstance(salt, str) or not re.fullmatch(r"[a-f0-9]{32}", salt)
                or not isinstance(password_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", password_hash)):
            raise ValueError("User account file contains invalid credentials")
        seen.add(username.casefold())
    return users


def save_users(users):
    USERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_path = tempfile.mkstemp(prefix="users-", suffix=".tmp", dir=str(USERS_FILE.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as users_file:
            json.dump(users, users_file, indent=2)
            users_file.write("\n")
        os.replace(temp_path, str(USERS_FILE))
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


def password_hash(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), PASSWORD_ITERATIONS
    ).hex()


def authenticate(username, password):
    if not isinstance(username, str) or not isinstance(password, str) or len(password) > 1024:
        return None
    if username.casefold() == USERNAME.casefold():
        if hmac.compare_digest(username, USERNAME) and hmac.compare_digest(password, PASSWORD):
            return {"username": USERNAME, "role": "admin"}
        password_hash(password, "0" * 32)
        return None
    with USERS_LOCK:
        user = next((entry for entry in load_users()
                     if entry["username"].casefold() == username.casefold()), None)
    if user is None:
        password_hash(password, "0" * 32)
        return None
    if hmac.compare_digest(password_hash(password, user["salt"]), user["passwordHash"]):
        return {"username": user["username"], "role": "viewer"}
    return None


def create_user(username, password):
    if not isinstance(username, str) or not USERNAME_PATTERN.fullmatch(username):
        raise ValueError("Username must be 3 to 32 letters, numbers, dots, underscores, or hyphens")
    if username.casefold() == USERNAME.casefold():
        raise ValueError("That username is reserved for the admin account")
    if not isinstance(password, str) or len(password) < 12 or len(password) > 1024:
        raise ValueError("Viewer password must be between 12 and 1024 characters")
    with USERS_LOCK:
        users = load_users()
        if any(user["username"].casefold() == username.casefold() for user in users):
            raise ValueError("That username already exists")
        if len(users) >= 100:
            raise ValueError("The maximum of 100 viewer accounts has been reached")
        salt = secrets.token_hex(16)
        users.append({
            "username": username,
            "salt": salt,
            "passwordHash": password_hash(password, salt),
        })
        save_users(users)
        return sorted((user["username"] for user in users), key=str.casefold)


def delete_user(username):
    with USERS_LOCK:
        users = load_users()
        remaining = [user for user in users if user["username"].casefold() != username.casefold()]
        if len(remaining) == len(users):
            raise ValueError("Viewer account not found")
        save_users(remaining)
    with SESSION_LOCK:
        for token, session in list(SESSIONS.items()):
            if session["username"].casefold() == username.casefold():
                SESSIONS.pop(token, None)
    return sorted((user["username"] for user in remaining), key=str.casefold)


def endpoint_revision():
    with CONFIG_LOCK:
        serialized = json.dumps(load_endpoints(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def fetch_registered_documents(brn, token):
    query = urllib.parse.urlencode({"pageSize": "150"})
    upstream_url = (
        "https://obrs-api.ursb.go.ug/incorporation/companies/continuous-filing/"
        "get-registered-documents/%s?%s" % (urllib.parse.quote(brn, safe=""), query)
    )
    request = urllib.request.Request(
        upstream_url,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/json",
            "User-Agent": "LocalEndpointLab/1.0",
        },
        method="GET",
    )
    opener = urllib.request.build_opener(NoRedirectHandler())
    try:
        response = opener.open(request, timeout=30)
    except urllib.error.HTTPError as error:
        response = error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return 502, {"error": "Could not reach the URSB API", "details": str(error)}

    try:
        status = response.getcode()
        raw_body = response.read(MAX_UPSTREAM_SIZE + 1)
    finally:
        response.close()
    if len(raw_body) > MAX_UPSTREAM_SIZE:
        return 502, {"error": "URSB response exceeds the 10 MB limit"}
    try:
        data = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        if 200 <= status < 300:
            return 502, {"error": "URSB returned a non-JSON response"}
        return status, {"error": "URSB returned a non-JSON error response"}
    return status, data


def fetch_payment_confirmation(prn, token):
    upstream_url = "https://obrs-api.ursb.go.ug/incorporation/transactions"
    body = json.dumps({"prn": prn}).encode("utf-8")
    request = urllib.request.Request(
        upstream_url,
        data=body,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": PAYMENT_CONFIRMATION_USER_AGENT,
        },
        method="POST",
    )
    opener = urllib.request.build_opener(NoRedirectHandler())
    try:
        response = opener.open(request, timeout=30)
    except urllib.error.HTTPError as error:
        response = error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return 502, {"error": "Could not reach the URSB API", "details": str(error)}

    try:
        status = response.getcode()
        raw_body = response.read(MAX_UPSTREAM_SIZE + 1)
    finally:
        response.close()
    if len(raw_body) > MAX_UPSTREAM_SIZE:
        return 502, {"error": "URSB response exceeds the 10 MB limit"}
    try:
        data = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        if 200 <= status < 300:
            return 502, {"error": "URSB returned a non-JSON response"}
        return status, {"error": "URSB returned a non-JSON error response"}
    return status, data


def fetch_client_document(signing_code):
    upstream_url = (
        "https://obrs-api.ursb.go.ug/incorporation/companies/continuous-filing/"
        "downloads/client-document/%s" % urllib.parse.quote(signing_code, safe="")
    )
    request = urllib.request.Request(
        upstream_url,
        headers={
            "Accept": "application/pdf, application/octet-stream, application/json, */*",
            "User-Agent": "LocalEndpointLab/1.0",
        },
        method="GET",
    )
    opener = urllib.request.build_opener(NoRedirectHandler())
    try:
        response = opener.open(request, timeout=30)
    except urllib.error.HTTPError as error:
        response = error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return 502, "application/json", json.dumps({
            "error": "Could not reach the URSB API",
            "details": str(error),
        }).encode("utf-8")

    try:
        status = response.getcode()
        content_type = response.headers.get_content_type()
        body = response.read(MAX_DOCUMENT_SIZE + 1)
    finally:
        response.close()
    if len(body) > MAX_DOCUMENT_SIZE:
        return 502, "application/json", json.dumps({
            "error": "Document exceeds the 25 MB limit",
        }).encode("utf-8")
    return status, content_type, body


class AppHandler(BaseHTTPRequestHandler):
    server_version = "LocalEndpointApp/1.0"

    def log_message(self, format_string, *args):
        print("%s - %s" % (self.address_string(), format_string % args))

    def send_json(self, status, data, headers=None):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if headers:
            for name, value in headers.items():
                self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def send_content(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json(400, {"error": "Invalid Content-Length"})
            return None
        if length < 0:
            self.send_json(400, {"error": "Invalid Content-Length"})
            return None
        if length > MAX_BODY_SIZE:
            self.send_json(413, {"error": "Request body is too large"})
            return None
        try:
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.send_json(400, {"error": "Request body must be valid JSON"})
            return None

    def session_token(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        morsel = cookie.get(SESSION_COOKIE)
        return morsel.value if morsel else None

    def is_authenticated(self):
        return self.session_user() is not None

    def session_user(self):
        token = self.session_token()
        if not token:
            return None
        with SESSION_LOCK:
            return SESSIONS.get(token)

    def is_admin(self):
        user = self.session_user()
        return user is not None and user["role"] == "admin"

    def find_endpoint(self, method, path):
        with CONFIG_LOCK:
            return next((entry for entry in load_endpoints()
                         if entry["method"] == method and entry["path"] == path), None)

    def run_configured_endpoint(self, method, path):
        if not self.is_authenticated():
            self.send_json(401, {"error": "Please log in first"})
            return
        endpoint = self.find_endpoint(method, path)
        if endpoint is None:
            self.send_json(404, {"error": "Route not found"})
            return
        for name in endpoint["requiredHeaders"]:
            actual_value = self.headers.get(name)
            if actual_value is None or not actual_value.strip():
                self.send_json(400, {"error": "Missing or incorrect required header", "header": name})
                return
        if method in {"POST", "PUT", "PATCH"}:
            length = self.headers.get("Content-Length")
            if length:
                try:
                    body_length = int(length)
                except ValueError:
                    self.send_json(400, {"error": "Invalid Content-Length"})
                    return
                if body_length < 0:
                    self.send_json(400, {"error": "Invalid Content-Length"})
                    return
                if body_length:
                    request_body = self.read_json()
                    if request_body is None:
                        return
        self.send_json(endpoint["expectedStatus"], endpoint["expectedBody"])

    def do_GET(self):
        parsed_url = urlparse(self.path)
        path = parsed_url.path
        if path == "/":
            try:
                body = INDEX.read_bytes()
            except OSError:
                self.send_error(500, "Could not read the app page")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/session":
            user = self.session_user()
            self.send_json(200, {
                "authenticated": user is not None,
                "username": user["username"] if user else None,
                "role": user["role"] if user else None,
            })
            return
        if not path.startswith("/api/"):
            self.send_json(404, {"error": "Route not found"})
            return
        if path == "/api/config-revision":
            if not self.is_authenticated():
                self.send_json(401, {"error": "Please log in first"})
                return
            self.send_json(200, {"revision": endpoint_revision()})
            return
        if path == "/api/endpoints":
            if not self.is_authenticated():
                self.send_json(401, {"error": "Please log in first"})
                return
            with CONFIG_LOCK:
                endpoints = [{
                    "name": item["name"],
                    "method": item["method"],
                    "path": item["path"],
                    "expectedName": item["expectedName"],
                    "requiredHeaders": item["requiredHeaders"],
                } for item in load_endpoints()]
            self.send_json(200, {"endpoints": endpoints})
            return
        if path == "/api/admin/endpoints":
            if not self.is_admin():
                self.send_json(403 if self.is_authenticated() else 401, {"error": "Admin access required"})
                return
            with CONFIG_LOCK:
                self.send_json(200, {"endpoints": load_endpoints()})
            return
        if path == "/api/admin/users":
            if not self.is_admin():
                self.send_json(403 if self.is_authenticated() else 401, {"error": "Admin access required"})
                return
            with USERS_LOCK:
                users = sorted((user["username"] for user in load_users()), key=str.casefold)
            self.send_json(200, {"users": users})
            return
        if path == REGISTERED_DOCUMENTS_PATH:
            if not self.is_authenticated():
                self.send_json(401, {"error": "Please log in first"})
                return
            try:
                query = urllib.parse.parse_qs(parsed_url.query, keep_blank_values=True, max_num_fields=4)
            except ValueError:
                self.send_json(400, {"error": "Invalid query parameters"})
                return
            brn_values = query.get("brn", [])
            if len(brn_values) != 1 or not re.fullmatch(r"[A-Za-z0-9-]{1,40}", brn_values[0]):
                self.send_json(400, {"error": "Provide one valid BRN"})
                return
            authorization = self.headers.get("Authorization", "")
            scheme, separator, token = authorization.partition(" ")
            if (not separator or scheme.lower() != "bearer" or not token
                    or len(token) > 8192 or "\r" in token or "\n" in token):
                self.send_json(401, {"error": "Provide a valid bearer token"})
                return
            status, data = fetch_registered_documents(brn_values[0], token)
            self.send_json(status, data)
            return
        self.run_configured_endpoint("GET", path)

    def do_POST(self):
        self.handle_non_get("POST")

    def do_PUT(self):
        self.handle_non_get("PUT")

    def do_PATCH(self):
        self.handle_non_get("PATCH")

    def do_DELETE(self):
        self.handle_non_get("DELETE")

    def handle_non_get(self, method):
        path = urlparse(self.path).path
        if path == "/api/login" and method == "POST":
            data = self.read_json()
            if data is None:
                return
            username = data.get("username") if isinstance(data, dict) else None
            password = data.get("password") if isinstance(data, dict) else None
            identity = authenticate(username, password)
            if identity is None:
                self.send_json(401, {"error": "Invalid username or password"})
                return
            token = secrets.token_urlsafe(32)
            with SESSION_LOCK:
                SESSIONS[token] = identity
            self.send_json(200, {
                "authenticated": True,
                "username": identity["username"],
                "role": identity["role"],
            }, {
                "Set-Cookie": "%s=%s; HttpOnly; SameSite=Strict; Path=/%s" % (
                    SESSION_COOKIE, token, "; Secure" if SECURE_COOKIE else ""
                )
            })
            return
        if path == "/api/logout" and method == "POST":
            token = self.session_token()
            if token:
                with SESSION_LOCK:
                    SESSIONS.pop(token, None)
            self.send_json(200, {"authenticated": False}, {
                "Set-Cookie": "%s=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0%s" % (
                    SESSION_COOKIE, "; Secure" if SECURE_COOKIE else ""
                )
            })
            return
        if path == "/api/admin/endpoints" and method == "PUT":
            if not self.is_admin():
                self.send_json(403 if self.is_authenticated() else 401, {"error": "Admin access required"})
                return
            data = self.read_json()
            if data is None:
                return
            try:
                with CONFIG_LOCK:
                    endpoints = save_endpoints(data.get("endpoints") if isinstance(data, dict) else None)
                    revision = endpoint_revision()
            except ValueError as error:
                self.send_json(400, {"error": str(error)})
                return
            except OSError as error:
                self.send_json(500, {"error": "Could not save endpoint configuration", "details": str(error)})
                return
            self.send_json(200, {
                "endpoints": endpoints,
                "revision": revision,
                "saved": True,
            })
            return
        if path == "/api/admin/users" and method == "POST":
            if not self.is_admin():
                self.send_json(403 if self.is_authenticated() else 401, {"error": "Admin access required"})
                return
            data = self.read_json()
            if data is None:
                return
            username = data.get("username") if isinstance(data, dict) else None
            password = data.get("password") if isinstance(data, dict) else None
            try:
                users = create_user(username, password)
            except ValueError as error:
                self.send_json(400, {"error": str(error)})
                return
            except OSError as error:
                self.send_json(500, {"error": "Could not save viewer account", "details": str(error)})
                return
            self.send_json(201, {"users": users, "created": True})
            return
        if path.startswith("/api/admin/users/") and method == "DELETE":
            if not self.is_admin():
                self.send_json(403 if self.is_authenticated() else 401, {"error": "Admin access required"})
                return
            username = urllib.parse.unquote(path[len("/api/admin/users/"):])
            if not USERNAME_PATTERN.fullmatch(username):
                self.send_json(400, {"error": "Invalid username"})
                return
            try:
                users = delete_user(username)
            except ValueError as error:
                self.send_json(404, {"error": str(error)})
                return
            except OSError as error:
                self.send_json(500, {"error": "Could not remove viewer account", "details": str(error)})
                return
            self.send_json(200, {"users": users, "deleted": True})
            return
        if path == CLIENT_DOCUMENT_PATH and method == "POST":
            if not self.is_authenticated():
                self.send_json(401, {"error": "Please log in first"})
                return
            data = self.read_json()
            if data is None:
                return
            signing_code = data.get("signingCode") if isinstance(data, dict) else None
            if not isinstance(signing_code, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", signing_code):
                self.send_json(400, {"error": "Provide a valid signing code"})
                return
            status, content_type, body = fetch_client_document(signing_code)
            self.send_content(status, content_type, body)
            return
        if path == PAYMENT_CONFIRMATION_PATH and method == "POST":
            if not self.is_authenticated():
                self.send_json(401, {"error": "Please log in first"})
                return
            data = self.read_json()
            if data is None:
                return
            prn = data.get("prn") if isinstance(data, dict) else None
            if not isinstance(prn, str) or not re.fullmatch(r"[0-9]{1,32}", prn):
                self.send_json(400, {"error": "A valid PRN is required"})
                return
            authorization = self.headers.get("Authorization", "")
            scheme, separator, token = authorization.partition(" ")
            if not separator or scheme.lower() != "bearer" or not token:
                self.send_json(401, {"error": "Bearer token is required"})
                return
            if len(token) > 8192 or "\r" in token or "\n" in token:
                self.send_json(401, {"error": "Bearer token is invalid"})
                return
            status, result = fetch_payment_confirmation(prn, token)
            self.send_json(status, result)
            return
        if not path.startswith("/api/"):
            self.send_json(404, {"error": "Route not found"})
            return
        self.run_configured_endpoint(method, path)


if __name__ == "__main__":
    url = "http://%s:%s" % (HOST, PORT)
    print("Local Endpoint App: %s" % url)
    if not IS_RENDER:
        threading.Thread(
            target=lambda: (threading.Event().wait(0.5), webbrowser.open(url)),
            daemon=True,
        ).start()
    ThreadingHTTPServer((HOST, PORT), AppHandler).serve_forever()
