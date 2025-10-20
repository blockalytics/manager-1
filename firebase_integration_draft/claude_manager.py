# Changes needed in manager.py to work with Firebase

# 1. UPDATE IMPORTS
# Replace:
# from functions.db.mongo import *
# With:
from functions.db.firebase import FirebaseConnection

# 2. UPDATE CONFIG READING
# Add Firebase config after existing config variables:
firebase_credentials_path = parser.read_configuration_variable("firebase_credentials_path", required=True)
firebase_project_id = parser.read_configuration_variable("firebase_project_id", required=True)

# 3. UPDATE CONNECTION INITIALIZATION
# Replace:
# mongo_connection = MongoConnection(mongo_url, schema_name, max_pool_size=mongo_max_pool_size)
# With:
firebase_connection = FirebaseConnection(
    credentials_path=firebase_credentials_path,
    project_id=firebase_project_id,
    schema_name=schema_name
)
print("opened Firebase connection")

# 4. UPDATE INDEX CREATION (optional - Firestore auto-indexes)
firebase_connection.mongo_create_index("apps", "app_name")


# ... rest of indexes ...

# 5. ADD UID EXTRACTION TO FLASK g OBJECT
# Add this helper function before the auth verification functions:
def get_current_uid():
    """Get the current user's Firebase UID from Flask g object"""
    return getattr(g, 'uid', None)


# 6. UPDATE TOKEN AUTH TO VERIFY FIREBASE ID TOKENS
# Replace the existing verify_token function with:
@token_auth.verify_token
def verify_token(token):
    # if auth_enabled is set to false then always allow access
    if auth_enabled is False:
        g.user_type = "local"
        g.uid = "default_user"  # Use a default UID when auth is disabled
        return True

    # Check if it's the admin token
    elif auth_token == token:
        g.user_type = "local"
        g.uid = "admin_user"  # Use admin UID
        return True

    # Try to verify as Firebase ID token
    else:
        try:
            success, uid, error = firebase_connection.verify_id_token(token)
            if success:
                g.user = uid
                g.user_type = "firebase"
                g.uid = uid
                return True
            else:
                # Fall back to checking DB users (for backward compatibility)
                allow_access = False
                user_list = firebase_connection.mongo_list_users(uid="admin_user")
                for user in user_list:
                    user_exists, user_json = firebase_connection.mongo_get_user(user, uid="admin_user")
                    if check_secret_matches(token, user_json["token"]) is True:
                        g.user = user
                        g.user_type = "db"
                        g.uid = "admin_user"  # DB users use admin context
                        allow_access = True
                return allow_access
        except Exception as e:
            print(f"Token verification error: {e}")
            return False


# 7. UPDATE ALL DATABASE CALLS TO INCLUDE uid PARAMETER
# For every firebase_connection method call, add uid=get_current_uid()
#
# Example changes:

# BEFORE:
# app_exists = firebase_connection.mongo_check_app_exists(app_name)
#
# AFTER:
# app_exists = firebase_connection.mongo_check_app_exists(app_name, uid=get_current_uid())

# Here are all the places that need updating:

# In create_app():
@app.route('/api/' + API_VERSION + '/apps/<app_name>', methods=["POST"])
@multi_auth.login_required
@check_authorization_wrapper(permission_needed="rw", permission_object_type="apps")
def create_app(app_name):
    app_exists = firebase_connection.mongo_check_app_exists(app_name, uid=get_current_uid())
    if app_exists is True:
        return jsonify({"app_exists": True}), 403
    # ... rest of validation ...
    app_json = firebase_connection.mongo_add_app(
        app_name, starting_ports, containers_per, env_vars, docker_image,
        running, networks, volumes, devices, privileged, rolling_restart,
        uid=get_current_uid()
    )
    return dumps(app_json), 200


# In delete_app():
@app.route('/api/' + API_VERSION + '/apps/<app_name>', methods=["DELETE"])
@multi_auth.login_required
@check_authorization_wrapper(permission_needed="rw", permission_object_type="apps")
def delete_app(app_name):
    app_exists = firebase_connection.mongo_check_app_exists(app_name, uid=get_current_uid())
    if app_exists is False:
        return jsonify({"app_exists": False}), 403
    firebase_connection.mongo_remove_app(app_name, uid=get_current_uid())
    return "{}", 200


# In restart_app():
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


# In list_apps():
@app.route('/api/' + API_VERSION + '/apps', methods=["GET"])
@retry(stop_max_attempt_number=3, wait_exponential_multiplier=200, wait_exponential_max=500)
@multi_auth.login_required
def list_apps():
    nebula_apps_list = firebase_connection.mongo_list_apps(uid=get_current_uid())
    return jsonify({"apps": nebula_apps_list}), 200


# And similarly for ALL other endpoints that use firebase_connection methods.

# 8. UPDATE check_authorized FUNCTION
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


# 9. COMPLETE EXAMPLE OF AN UPDATED ENDPOINT:
@app.route('/api/' + API_VERSION + '/apps/<app_name>/update', methods=["POST"])
@multi_auth.login_required
@check_authorization_wrapper(permission_needed="rw", permission_object_type="apps")
def update_app(app_name):
    uid = get_current_uid()

    # Check app exists
    app_exists = firebase_connection.mongo_check_app_exists(app_name, uid=uid)
    if app_exists is False:
        return jsonify({"app_exists": False}), 403

    # Get and validate parameters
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

    # Validate ports
    ports_check_return_message, port_check_return_code = check_ports_valid_range(starting_ports)
    if port_check_return_code >= 300:
        return ports_check_return_message, port_check_return_code

    # Update in Firebase with UID
    app_json = firebase_connection.mongo_update_app(
        app_name, starting_ports, containers_per, env_vars, docker_image,
        running, networks, volumes, devices, privileged, rolling_restart,
        uid=uid
    )
    return dumps(app_json), 202


# 10. HANDLE get_device_group_info SPECIALLY
# This endpoint fetches multiple apps/cron_jobs, so needs multiple uid parameters:
@app.route('/api/' + API_VERSION + '/device_groups/<device_group>/info', methods=["GET"])
@cached(cache=TTLCache(maxsize=cache_max_size, ttl=cache_time))
@retry(stop_max_attempt_number=3, wait_exponential_multiplier=200, wait_exponential_max=500)
@multi_auth.login_required
@check_authorization_wrapper(permission_needed="ro", permission_object_type="device_groups")
def get_device_group_info(device_group):
    uid = get_current_uid()

    device_group_exists, device_group_json = firebase_connection.mongo_get_device_group(device_group, uid=uid)
    if device_group_exists is False:
        return jsonify({"device_group_exists": False}), 403

    device_group_config = {
        "apps": [],
        "apps_list": [],
        "prune_id": device_group_json["prune_id"],
        "cron_jobs": [],
        "cron_jobs_list": [],
        "device_group_id": device_group_json["device_group_id"]
    }

    for device_app in device_group_json["apps"]:
        app_exists, app_json = firebase_connection.mongo_get_app(device_app, uid=uid)
        if app_exists is True:
            device_group_config["apps"].append(app_json)
            device_group_config["apps_list"].append(app_json["app_name"])

    for device_cron_job in device_group_json["cron_jobs"]:
        cron_job_exists, cron_job_json = firebase_connection.mongo_get_cron_job(device_cron_job, uid=uid)
        if cron_job_exists is True:
            device_group_config["cron_jobs"].append(cron_job_json)
            device_group_config["cron_jobs_list"].append(cron_job_json["cron_job_name"])

    return dumps(device_group_config), 200