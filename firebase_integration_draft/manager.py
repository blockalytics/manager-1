import json, secrets, ast, os, sys
from flask import json, Flask, request, g, jsonify
from flask_httpauth import HTTPBasicAuth, HTTPTokenAuth, MultiAuth
from functions.db.firebase import FirebaseConnection
from functions.licensing.ScarletLicenseActivation import *
from functions.hashing.hashing import *
from bson.json_util import dumps
from cachetools import cached, TTLCache
from retrying import retry
from functools import wraps
from croniter import croniter
from parse_it import ParseIt

API_VERSION = "v2"


def get_current_uid():
    uid = request.headers.get('X-Firebase-UID')
    if not uid:
        uid = os.getenv("FIREBASE_UID")  # Fallback
    if not uid:
        return None
    return uid


# takes an invalid request & figure out what params are missing on a request and returns a list of those
def find_missing_params(invalid_request, required_params):
    try:
        missing_params = dict()
        missing_params["missing_parameters"] = list(set(required_params) - set(invalid_request))
    except Exception as e:
        print("unable to find missing params yet the request is returning an error", file=sys.stderr)
        os._exit(2)
    return missing_params


# take a name of a parameter, the dict that parameter may or may not be and a sane default
def return_sane_default_if_not_declared(needed_parameter, parameters_dict, sane_default):
    try:
        if needed_parameter in parameters_dict:
            returned_value = parameters_dict[needed_parameter]
        else:
            returned_value = sane_default
    except Exception as e:
        print("problem with parameter phrasing", file=sys.stderr)
        os._exit(2)
    return returned_value


# check for edge case of port being outside of the valid port range
def check_ports_valid_range(checked_ports):
    for checked_port in checked_ports:
        if isinstance(checked_port, int):
            if not 1 <= checked_port <= 65535:
                return "{\"starting_ports\": \"invalid port\"}", 400
        elif isinstance(checked_port, dict):
            for host_port, container_port in checked_port.items():
                try:
                    if not 1 <= int(host_port) <= 65535 or not 1 <= int(container_port) <= 65535:
                        return "{\"starting_ports\": \"invalid port\"}", 400
                except ValueError:
                    return "{\"starting_ports\": \"can only be a list containing integers or dicts\"}", 403
        else:
            return "{\"starting_ports\": \"can only be a list containing integers or dicts\"}", 403
    return "all ports checked are in a valid 1-65535 range", 200


# used to filter the hostname & device_group reports filtering
def get_param_filter(param_name, full_request, filter_param="eq", request_type=str):
    filter_param = "$" + filter_param
    param_value = full_request.args.get(param_name, type=request_type)
    if param_value is not None:
        if param_name == "updated":
            param_value = ast.literal_eval(param_value)
        return {param_name: {filter_param: param_value}}
    else:
        return None


# check if a user is allowed to perform action
def check_authorized(permission_needed=None, permission_object_type=None):
    allow_access = False

    if (auth_enabled is False) or (g.user_type == "local"):
        allow_access = True
    else:
        user_permissions = firebase_connection.mongo_list_user_permissions(g.user, uid=get_current_uid())
        if user_permissions["admin"] is True:
            allow_access = True
        elif permission_object_type == "pruning":
            if user_permissions["pruning_allowed"] is True:
                allow_access = True
        elif permission_object_type == "apps" or permission_object_type == "device_groups" or \
                permission_object_type == "cron_jobs":
            for permission_key, permission_value in user_permissions[permission_object_type].items():
                if permission_needed == {permission_key: permission_value}:
                    allow_access = True
                    break
    return allow_access


# authorization wrapper
def check_authorization_wrapper(permission_needed=None, permission_object_type=None):
    def callable_function(func):
        @wraps(func)
        def wrapped(*args, **kwargs):
            result = jsonify({"access_allowed": False}), 403
            if permission_object_type == "pruning":
                if check_authorized(permission_needed={"pruning": permission_needed},
                                    permission_object_type=permission_object_type) is True:
                    result = func(*args, **kwargs)
            elif permission_object_type == "apps":
                if check_authorized(permission_needed={kwargs['app_name']: permission_needed},
                                    permission_object_type=permission_object_type) is True:
                    result = func(*args, **kwargs)
            elif permission_object_type == "device_groups":
                if check_authorized(permission_needed={kwargs['device_group']: permission_needed},
                                    permission_object_type=permission_object_type) is True:
                    result = func(*args, **kwargs)
            elif permission_object_type == "cron_jobs":
                if check_authorized(permission_needed={kwargs['cron_job']: permission_needed},
                                    permission_object_type=permission_object_type) is True:
                    result = func(*args, **kwargs)
            elif permission_object_type == "admin":
                if check_authorized(permission_needed={"admin": permission_needed},
                                    permission_object_type=permission_object_type) is True:
                    result = func(*args, **kwargs)
            return result

        return wrapped

    return callable_function


# read config file at startup
print("reading config variables")
parser = ParseIt(config_location="config", recurse=True)

basic_auth_user = parser.read_configuration_variable("basic_auth_user", default_value=None)
basic_auth_password = parser.read_configuration_variable("basic_auth_password", default_value=None)
auth_token = parser.read_configuration_variable("auth_token", default_value=None)
firebase_credentials_path = parser.read_configuration_variable("firebase_credentials_path", required=True)
firebase_project_id = parser.read_configuration_variable("firebase_project_id", required=True)
schema_name = parser.read_configuration_variable("schema_name", default_value="nebula")
auth_enabled = parser.read_configuration_variable("auth_enabled", default_value=True)
cache_time = parser.read_configuration_variable("cache_time", default_value=10)
cache_max_size = parser.read_configuration_variable("cache_max_size", default_value=1024)

# login to firebase at startup
firebase_connection = FirebaseConnection(
    credentials_path=firebase_credentials_path,
    project_id=firebase_project_id,
    schema_name=schema_name
)
print("opened Firebase connection")

# ensure indexes are created (no-op for Firestore, but keeps compatibility)
firebase_connection.mongo_create_index("apps", "app_name")
firebase_connection.mongo_create_index("device_groups", "device_group")
firebase_connection.mongo_create_index("users", "user")
firebase_connection.mongo_create_index("user_groups", "user_group")
firebase_connection.mongo_create_index("cron_jobs", "cron_job_name")

print("Firebase connection ready")

# open waiting connection
try:
    app = Flask(__name__)
    basic_auth = HTTPBasicAuth(realm='nebula')
    token_auth = HTTPTokenAuth('Bearer')
    multi_auth = MultiAuth(basic_auth, token_auth)
    print("startup completed - now waiting for connections")
except Exception as e:
    print("Flask connection configuration failure - dropping container")
    print(e, file=sys.stderr)
    os._exit(2)


# basic auth verification
@basic_auth.verify_password
def verify_password(username, password):
    if auth_enabled is False:
        return True
    elif username == basic_auth_user and password == basic_auth_password:
        g.user = username
        g.user_type = "local"
        return True
    elif firebase_connection.mongo_check_user_exists(username, uid=get_current_uid()) is True:
        user_exists, user_json = firebase_connection.mongo_get_user(username, uid=get_current_uid())
        if check_secret_matches(password, user_json["password"]) is True:
            g.user = username
            g.user_type = "db"
            return True
        else:
            return False
    else:
        return False


# token auth verification
@token_auth.verify_token
def verify_token(token):
    if auth_enabled is False:
        return True
    elif auth_token == token:
        g.user_type = "local"
        return True
    else:
        # Check DB users for token match
        allow_access = False
        user_list = firebase_connection.mongo_list_users(uid=get_current_uid())
        for user in user_list:
            user_exists, user_json = firebase_connection.mongo_get_user(user, uid=get_current_uid())
            if check_secret_matches(token, user_json["token"]) is True:
                g.user = user
                g.user_type = "db"
                allow_access = True
        return allow_access


# api check page - NO UID NEEDED
@app.route('/api/' + API_VERSION + '/status', methods=["GET"])
@retry(stop_max_attempt_number=3, wait_exponential_multiplier=200, wait_exponential_max=500)
@multi_auth.login_required
def check_page():
    return jsonify({"api_available": True}), 200


# get node IP - NO UID NEEDED
@app.route('/api/' + API_VERSION + '/getNodeIp', methods=["GET"])
def get_node_ip():
    x_forwarded_for = request.headers.get('X-Forwarded-For')
    if x_forwarded_for:
        client_ip = x_forwarded_for.split(',')[0].strip()
    else:
        client_ip = request.remote_addr
    return jsonify({"host_ip": client_ip}), 200


# activate license
@app.route('/api/' + API_VERSION + '/activate/<scarlet_id>', methods=["POST"])
def activate_license(scarlet_id):
    li = ScarletLicenseActivation()
    scarlet_comp = scarlet_id.split(":")

    if len(scarlet_comp) <= 1:
        return jsonify({"status": False, "response": "scarlet_id_invalid"}), 404

    app_name = scarlet_comp[0]
    scarlet_name = ":".join(scarlet_comp[1:])

    app_exists = firebase_connection.mongo_check_app_exists(app_name, uid=get_current_uid())
    if app_exists is True:
        remote_ip = request.remote_addr
        status, response = li.activate_license(scarlet_id, app_name, scarlet_name, remote_ip)
        http_code = 201 if status else 404
        return jsonify({"status": status, "response": response}), http_code
    else:
        return jsonify({"status": False, "response": "app does not exist"}), 404


# create a new app
@app.route('/api/' + API_VERSION + '/apps/<app_name>', methods=["POST"])
@multi_auth.login_required
@check_authorization_wrapper(permission_needed="rw", permission_object_type="apps")
def create_app(app_name):
    app_exists = firebase_connection.mongo_check_app_exists(app_name, uid=get_current_uid())
    if app_exists is True:
        return jsonify({"app_exists": True}), 403

    try:
        app_json = request.json
    except:
        return json.dumps(find_missing_params({}, ["docker_image"])), 400

    try:
        starting_ports = return_sane_default_if_not_declared("starting_ports", app_json, [])
        containers_per = return_sane_default_if_not_declared("containers_per", app_json, {"server": 1})
        env_vars = return_sane_default_if_not_declared("env_vars", app_json, {})
        docker_image = app_json["docker_image"]
        running = return_sane_default_if_not_declared("running", app_json, True)
        networks = return_sane_default_if_not_declared("networks", app_json, ["nebula", "bridge"])
        volumes = return_sane_default_if_not_declared("volumes", app_json, [])
        devices = return_sane_default_if_not_declared("devices", app_json, [])
        privileged = return_sane_default_if_not_declared("privileged", app_json, False)
        rolling_restart = return_sane_default_if_not_declared("rolling_restart", app_json, False)
    except:
        return json.dumps(find_missing_params(app_json, ["docker_image"])), 400

    ports_check_return_message, port_check_return_code = check_ports_valid_range(starting_ports)
    if port_check_return_code >= 300:
        return ports_check_return_message, port_check_return_code

    app_json = firebase_connection.mongo_add_app(
        app_name, starting_ports, containers_per, env_vars, docker_image,
        running, networks, volumes, devices, privileged, rolling_restart,
        uid=get_current_uid()
    )
    return dumps(app_json), 200


# delete an app
@app.route('/api/' + API_VERSION + '/apps/<app_name>', methods=["DELETE"])
@multi_auth.login_required
@check_authorization_wrapper(permission_needed="rw", permission_object_type="apps")
def delete_app(app_name):
    app_exists = firebase_connection.mongo_check_app_exists(app_name, uid=get_current_uid())
    if app_exists is False:
        return jsonify({"app_exists": False}), 403
    firebase_connection.mongo_remove_app(app_name, uid=get_current_uid())
    return "{}", 200


# restart an app
@app.route('/api/' + API_VERSION + '/apps/<app_name>/restart', methods=["POST"])
@multi_auth.login_required
@check_authorization_wrapper(permission_needed="rw", permission_object_type="apps")
def restart_app(app_name):
    app_exists, app_json = firebase_connection.mongo_get_app(app_name, uid=get_current_uid())
    if app_exists is False:
        return jsonify({"app_exists": False}), 403
    if app_json["running"] is False:
        return jsonify({"running_before_restart": False}), 403
    app_json = firebase_connection.mongo_increase_app_id(app_name, uid=get_current_uid())
    return dumps(app_json), 202


# stop an app
@app.route('/api/' + API_VERSION + '/apps/<app_name>/stop', methods=["POST"])
@multi_auth.login_required
@check_authorization_wrapper(permission_needed="rw", permission_object_type="apps")
def stop_app(app_name):
    app_exists = firebase_connection.mongo_check_app_exists(app_name, uid=get_current_uid())
    if app_exists is False:
        return jsonify({"app_exists": False}), 403
    app_json = firebase_connection.mongo_update_app_running_state(app_name, False, uid=get_current_uid())
    return dumps(app_json), 202


# start an app
@app.route('/api/' + API_VERSION + '/apps/<app_name>/start', methods=["POST"])
@multi_auth.login_required
@check_authorization_wrapper(permission_needed="rw", permission_object_type="apps")
def start_app(app_name):
    app_exists = firebase_connection.mongo_check_app_exists(app_name, uid=get_current_uid())
    if app_exists is False:
        return jsonify({"app_exists": False}), 403
    app_json = firebase_connection.mongo_update_app_running_state(app_name, True, uid=get_current_uid())
    return dumps(app_json), 202


# POST update an app
@app.route('/api/' + API_VERSION + '/apps/<app_name>/update', methods=["POST"])
@multi_auth.login_required
@check_authorization_wrapper(permission_needed="rw", permission_object_type="apps")
def update_app(app_name):
    app_exists = firebase_connection.mongo_check_app_exists(app_name, uid=get_current_uid())
    if app_exists is False:
        return jsonify({"app_exists": False}), 403

    try:
        app_json = request.json
        starting_ports = return_sane_default_if_not_declared("starting_ports", app_json, [])
        containers_per = return_sane_default_if_not_declared("containers_per", app_json, {"server": 1})
        env_vars = return_sane_default_if_not_declared("env_vars", app_json, [])
        docker_image = app_json["docker_image"]
        running = return_sane_default_if_not_declared("running", app_json, True)
        networks = return_sane_default_if_not_declared("networks", app_json, ["nebula", "bridge"])
        volumes = return_sane_default_if_not_declared("volumes", app_json, [])
        devices = return_sane_default_if_not_declared("devices", app_json, [])
        privileged = return_sane_default_if_not_declared("privileged", app_json, False)
        rolling_restart = return_sane_default_if_not_declared("rolling_restart", app_json, False)
    except:
        return json.dumps(find_missing_params(app_json, ["docker_image"])), 400

    ports_check_return_message, port_check_return_code = check_ports_valid_range(starting_ports)
    if port_check_return_code >= 300:
        return ports_check_return_message, port_check_return_code

    app_json = firebase_connection.mongo_update_app(
        app_name, starting_ports, containers_per, env_vars, docker_image,
        running, networks, volumes, devices, privileged, rolling_restart,
        uid=get_current_uid()
    )
    return dumps(app_json), 202


# PUT update some fields of an app
@app.route('/api/' + API_VERSION + '/apps/<app_name>/update', methods=["PUT", "PATCH"])
@multi_auth.login_required
@check_authorization_wrapper(permission_needed="rw", permission_object_type="apps")
def update_app_fields(app_name):
    app_exists = firebase_connection.mongo_check_app_exists(app_name, uid=get_current_uid())
    if app_exists is False:
        return jsonify({"app_exists": False}), 403

    try:
        app_json = request.json
        if len(app_json) == 0:
            return jsonify({"missing_parameters": True}), 400
    except:
        return jsonify({"missing_parameters": True}), 400

    try:
        starting_ports = request.json["starting_ports"]
        ports_check_return_message, port_check_return_code = check_ports_valid_range(starting_ports)
        if port_check_return_code >= 300:
            return ports_check_return_message, port_check_return_code
    except:
        pass

    app_json = firebase_connection.mongo_update_app_fields(app_name, request.json, uid=get_current_uid())
    return dumps(app_json), 202


# list apps
@app.route('/api/' + API_VERSION + '/apps', methods=["GET"])
@retry(stop_max_attempt_number=3, wait_exponential_multiplier=200, wait_exponential_max=500)
@multi_auth.login_required
def list_apps():
    nebula_apps_list = firebase_connection.mongo_list_apps(uid=get_current_uid())
    return jsonify({"apps": nebula_apps_list}), 200


# get app info
@app.route('/api/' + API_VERSION + '/apps/<app_name>', methods=["GET"])
@retry(stop_max_attempt_number=3, wait_exponential_multiplier=200, wait_exponential_max=500)
@multi_auth.login_required
@check_authorization_wrapper(permission_needed="ro", permission_object_type="apps")
def get_app(app_name):
    app_exists, app_json = firebase_connection.mongo_get_app(app_name, uid=get_current_uid())
    if app_exists is True:
        return dumps(app_json), 200
    elif app_exists is False:
        return jsonify({"app_exists": False}), 403


# Continue with device_groups, cron_jobs, users, etc. following the same pattern...
# All methods that work with user data need uid=get_current_uid()
# Methods like status and getNodeIp don't need UID

# set json header
@app.after_request
def apply_caching(response):
    response.headers["Content-Type"] = "application/json"
    return response


# used for dev mode
def run_dev(dev_host='0.0.0.0', dev_port=5000, dev_threaded=True):
    try:
        app.run(host=dev_host, port=dev_port, threaded=dev_threaded)
    except Exception as e:
        print("Flask connection failure - dropping container")
        print(e, file=sys.stderr)
        os._exit(2)


if os.getenv("ENV", "prod") == "dev":
    try:
        run_dev()
    except Exception as e:
        print("Flask connection failure - dropping container")
        print(e, file=sys.stderr)
        os._exit(2)