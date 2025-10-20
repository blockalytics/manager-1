import sys
import os
from google.cloud import firestore
from google.oauth2 import service_account
from firebase_admin import credentials, initialize_app
import firebase_admin


class FirebaseConnection:

    def __init__(self, credentials_path, project_id, schema_name="nebula"):
        """
        Initialize Firebase connection using service account (admin access).
        Each user's data is scoped by their UID provided at method call time.

        Args:
            credentials_path: Path to service account JSON file
            project_id: Your Firebase project ID
            schema_name: Schema/namespace prefix (default: "nebula")
        """
        try:
            # Initialize Firebase Admin SDK
            if credentials_path:
                cred = credentials.Certificate(credentials_path)
                if not firebase_admin._apps:
                    initialize_app(cred)
            else:
                if not firebase_admin._apps:
                    initialize_app()

            # Initialize Firestore client with admin credentials
            if credentials_path:
                creds = service_account.Credentials.from_service_account_file(credentials_path)
                self.db = firestore.Client(project=project_id, credentials=creds)
            else:
                self.db = firestore.Client(project=project_id)

            self.schema_name = schema_name
            self.project_id = project_id

        except Exception as e:
            print("error connecting to firebase")
            print(e, file=sys.stderr)
            os._exit(2)

    def _get_user_collection(self, uid, collection_name):
        """
        Get a user-scoped collection reference.
        Data structure: users/{uid}/{schema_name}_{collection_name}/{doc_id}
        """
        return self.db.collection("users").document(uid).collection(f"{self.schema_name}_{collection_name}")

    def mongo_create_index(self, collection_name, collection_index):
        """
        Firestore handles indexes automatically or via Firebase console.
        This is a no-op for compatibility.
        """
        print(f"Note: Create index for {collection_index} on {collection_name} in Firebase console if needed")
        pass

    # APP METHODS

    def mongo_get_app(self, app_name, uid):
        """Get app data for a specific user"""
        collection = self._get_user_collection(uid, "apps")
        doc_ref = collection.document(app_name)
        doc = doc_ref.get()

        if doc.exists:
            result = doc.to_dict()
            return True, result
        else:
            return False, None

    def mongo_check_app_exists(self, app_name, uid):
        result, _ = self.mongo_get_app(app_name, uid=uid)
        return result

    def mongo_update_app(self, app_name, starting_ports, containers_per, env_vars, docker_image,
                         running, networks, volumes, devices, privileged, rolling_restart, uid):
        collection = self._get_user_collection(uid, "apps")
        doc_ref = collection.document(app_name)

        update_data = {
            'app_id': firestore.Increment(1),
            'app_name': app_name,
            'starting_ports': starting_ports,
            'containers_per': containers_per,
            'env_vars': env_vars,
            'docker_image': docker_image,
            'running': running,
            'networks': networks,
            'volumes': volumes,
            'devices': devices,
            'privileged': privileged,
            'rolling_restart': rolling_restart
        }

        doc_ref.set(update_data, merge=True)

        _, result = self.mongo_get_app(app_name, uid=uid)
        return result

    def mongo_list_app_envvars(self, app_name, uid):
        _, result = self.mongo_get_app(app_name, uid=uid)
        return result["env_vars"] if result else None

    def mongo_update_app_envars(self, app_name, env_vars, uid):
        collection = self._get_user_collection(uid, "apps")
        doc_ref = collection.document(app_name)
        doc_ref.update({
            'app_id': firestore.Increment(1),
            'env_vars': env_vars
        })

        _, result = self.mongo_get_app(app_name, uid=uid)
        return result

    def mongo_update_app_fields(self, app_name, update_fields_dict, uid):
        collection = self._get_user_collection(uid, "apps")
        doc_ref = collection.document(app_name)
        update_fields_dict['app_id'] = firestore.Increment(1)
        doc_ref.update(update_fields_dict)

        _, result = self.mongo_get_app(app_name, uid=uid)
        return result

    def mongo_list_app_containers_per(self, app_name, uid):
        _, result = self.mongo_get_app(app_name, uid=uid)
        return result["containers_per"] if result else None

    def mongo_update_app_containers_per(self, app_name, containers_per, uid):
        collection = self._get_user_collection(uid, "apps")
        doc_ref = collection.document(app_name)
        doc_ref.update({
            'app_id': firestore.Increment(1),
            'containers_per': containers_per
        })

        _, result = self.mongo_get_app(app_name, uid=uid)
        return result

    def mongo_list_apps(self, uid):
        collection = self._get_user_collection(uid, "apps")
        apps_list = []
        docs = collection.stream()
        for doc in docs:
            data = doc.to_dict()
            if 'app_name' in data:
                apps_list.append(data['app_name'])
        return apps_list

    def mongo_add_app(self, app_name, starting_ports, containers_per, env_vars, docker_image,
                      running=True, networks=None, volumes=None, devices=None,
                      privileged=False, rolling_restart=False, uid=None):
        if volumes is None:
            volumes = []
        if devices is None:
            devices = []
        if networks is None:
            networks = ["nebula"]

        app_doc = {
            "app_id": 1,
            "app_name": app_name,
            "starting_ports": starting_ports,
            "containers_per": containers_per,
            "env_vars": env_vars,
            "docker_image": docker_image,
            "running": running,
            "networks": networks,
            "volumes": volumes,
            "devices": devices,
            "privileged": privileged,
            "rolling_restart": rolling_restart
        }

        collection = self._get_user_collection(uid, "apps")
        collection.document(app_name).set(app_doc)
        _, result = self.mongo_get_app(app_name, uid=uid)
        return result

    def mongo_remove_app(self, app_name, uid):
        collection = self._get_user_collection(uid, "apps")
        doc_ref = collection.document(app_name)
        doc_ref.delete()
        return {"deleted_count": 1}

    def mongo_list_app_starting_ports(self, app_name, uid):
        _, result = self.mongo_get_app(app_name, uid=uid)
        return result["starting_ports"] if result else None

    def mongo_update_app_starting_ports(self, app_name, starting_ports, uid):
        collection = self._get_user_collection(uid, "apps")
        doc_ref = collection.document(app_name)
        doc_ref.update({
            'app_id': firestore.Increment(1),
            'starting_ports': starting_ports
        })

        _, result = self.mongo_get_app(app_name, uid=uid)
        return result

    def mongo_increase_app_id(self, app_name, uid):
        collection = self._get_user_collection(uid, "apps")
        doc_ref = collection.document(app_name)
        doc_ref.update({'app_id': firestore.Increment(1)})

        _, result = self.mongo_get_app(app_name, uid=uid)
        return result

    def mongo_list_app_running_state(self, app_name, uid):
        _, result = self.mongo_get_app(app_name, uid=uid)
        return result["running"] if result else None

    def mongo_update_app_running_state(self, app_name, running, uid):
        collection = self._get_user_collection(uid, "apps")
        doc_ref = collection.document(app_name)
        doc_ref.update({
            'app_id': firestore.Increment(1),
            'running': running
        })

        _, result = self.mongo_get_app(app_name, uid=uid)
        return result

    # DEVICE GROUP METHODS

    def mongo_add_device_group(self, device_group, apps, cron_jobs, uid):
        app_doc = {
            "device_group_id": 1,
            "device_group": device_group,
            "apps": apps,
            "prune_id": 1,
            "cron_jobs": cron_jobs
        }

        collection = self._get_user_collection(uid, "device_groups")
        collection.document(device_group).set(app_doc)
        _, result = self.mongo_get_device_group(device_group, uid=uid)
        return result

    def mongo_increase_prune_id(self, device_group, uid):
        collection = self._get_user_collection(uid, "device_groups")
        doc_ref = collection.document(device_group)
        doc_ref.update({'prune_id': firestore.Increment(1)})

        _, result = self.mongo_get_device_group(device_group, uid=uid)
        return result

    def mongo_get_device_group(self, device_group, uid):
        collection = self._get_user_collection(uid, "device_groups")
        doc_ref = collection.document(device_group)
        doc = doc_ref.get()

        if doc.exists:
            result = doc.to_dict()
            return True, result
        else:
            return False, None

    def mongo_check_device_group_exists(self, device_group, uid):
        result, _ = self.mongo_get_device_group(device_group, uid=uid)
        return result

    def mongo_update_device_group(self, device_group, update_fields_dict, uid):
        collection = self._get_user_collection(uid, "device_groups")
        doc_ref = collection.document(device_group)
        update_fields_dict['device_group_id'] = firestore.Increment(1)
        doc_ref.update(update_fields_dict)

        _, result = self.mongo_get_device_group(device_group, uid=uid)
        return result

    def mongo_remove_device_group(self, device_group, uid):
        collection = self._get_user_collection(uid, "device_groups")
        doc_ref = collection.document(device_group)
        doc_ref.delete()
        return {"deleted_count": 1}

    def mongo_list_device_groups(self, uid):
        collection = self._get_user_collection(uid, "device_groups")
        device_groups = []
        docs = collection.stream()
        for doc in docs:
            data = doc.to_dict()
            if 'device_group' in data:
                device_groups.append(data['device_group'])
        return device_groups

    # REPORTS METHODS

    def mango_list_paginated_filtered_reports(self, page_size=10, last_id=None, filters=None, uid=None):
        if filters is None:
            filters = {}

        collection = self._get_user_collection(uid, "reports")
        query = collection

        # Apply filters
        for key, value in filters.items():
            if key != '_id':
                query = query.where(key, "==", value)

        # Order by document ID
        query = query.order_by('__name__')

        # Start after last document if provided
        if last_id is not None:
            last_doc_ref = collection.document(last_id)
            query = query.start_after(last_doc_ref)

        # Limit results
        query = query.limit(page_size)

        # Execute query
        docs = list(query.stream())

        if not docs:
            return None, None

        # Convert to list of dicts with document ID as _id
        data = []
        for doc in docs:
            doc_data = doc.to_dict()
            doc_data['_id'] = doc.id
            data.append(doc_data)

        # Get last document ID
        last_id = docs[-1].id

        return data, last_id

    # USER METHODS (stored in user's own subcollection)

    def mongo_list_users(self, uid):
        collection = self._get_user_collection(uid, "users")
        users_list = []
        docs = collection.stream()
        for doc in docs:
            data = doc.to_dict()
            if 'user_name' in data:
                users_list.append(data['user_name'])
        return users_list

    def mongo_check_user_exists(self, user_name, uid):
        result, _ = self.mongo_get_user(user_name, uid=uid)
        return result

    def mongo_get_user(self, user_name, uid):
        collection = self._get_user_collection(uid, "users")
        doc_ref = collection.document(user_name)
        doc = doc_ref.get()

        if doc.exists:
            result = doc.to_dict()
            return True, result
        else:
            return False, None

    def mongo_delete_user(self, user_name, uid):
        collection = self._get_user_collection(uid, "users")
        doc_ref = collection.document(user_name)
        doc_ref.delete()
        return {"deleted_count": 1}

    def mongo_add_user(self, user_name, password, token, uid):
        user_doc = {
            "user_name": user_name,
            "password": password,
            "token": token
        }

        collection = self._get_user_collection(uid, "users")
        collection.document(user_name).set(user_doc)
        _, result = self.mongo_get_user(user_name, uid=uid)
        return result

    def mongo_update_user(self, user_name, update_fields_dict, uid):
        collection = self._get_user_collection(uid, "users")
        doc_ref = collection.document(user_name)
        doc_ref.update(update_fields_dict)

        _, result = self.mongo_get_user(user_name, uid=uid)
        return result

    # USER GROUP METHODS

    def mongo_check_user_group_exists(self, user_group, uid):
        result, _ = self.mongo_get_user_group(user_group, uid=uid)
        return result

    def mongo_add_user_group(self, user_group, group_members, pruning_allowed, apps,
                             device_groups, admin, cron_jobs, uid):
        user_group_doc = {
            "user_group": user_group,
            "group_members": group_members,
            "pruning_allowed": pruning_allowed,
            "apps": apps,
            "device_groups": device_groups,
            "admin": admin,
            "cron_jobs": cron_jobs
        }

        collection = self._get_user_collection(uid, "user_groups")
        collection.document(user_group).set(user_group_doc)
        _, result = self.mongo_get_user_group(user_group, uid=uid)
        return result

    def mongo_update_user_group(self, user_group, update_fields_dict, uid):
        collection = self._get_user_collection(uid, "user_groups")
        doc_ref = collection.document(user_group)
        doc_ref.update(update_fields_dict)

        _, result = self.mongo_get_user_group(user_group, uid=uid)
        return result

    def mongo_delete_user_group(self, user_group, uid):
        collection = self._get_user_collection(uid, "user_groups")
        doc_ref = collection.document(user_group)
        doc_ref.delete()
        return {"deleted_count": 1}

    def mongo_list_user_groups(self, uid):
        collection = self._get_user_collection(uid, "user_groups")
        user_groups_list = []
        docs = collection.stream()
        for doc in docs:
            data = doc.to_dict()
            if 'user_group' in data:
                user_groups_list.append(data['user_group'])
        return user_groups_list

    def mongo_get_user_group(self, user_group, uid):
        collection = self._get_user_collection(uid, "user_groups")
        doc_ref = collection.document(user_group)
        doc = doc_ref.get()

        if doc.exists:
            result = doc.to_dict()
            return True, result
        else:
            return False, None

    def mongo_list_user_permissions(self, user_name, uid):
        user_permissions = {
            "apps": {},
            "device_groups": {},
            "admin": False,
            "pruning_allowed": False,
            "cron_jobs": {}
        }

        collection = self._get_user_collection(uid, "user_groups")
        query = collection.where("group_members", "array_contains", user_name)

        docs = query.stream()
        for doc in docs:
            user_group = doc.to_dict()

            if user_group.get("admin") is True:
                user_permissions["admin"] = True
            if user_group.get("pruning_allowed") is True:
                user_permissions["pruning_allowed"] = True

            user_permissions["apps"].update(user_group.get("apps", {}))
            user_permissions["device_groups"].update(user_group.get("device_groups", {}))
            user_permissions["cron_jobs"].update(user_group.get("cron_jobs", {}))

        return user_permissions

    # CRON JOB METHODS

    def mongo_add_cron_job(self, cron_job_name, schedule, env_vars, docker_image,
                           running=True, networks=None, volumes=None, devices=None,
                           privileged=False, uid=None):
        if volumes is None:
            volumes = []
        if devices is None:
            devices = []
        if networks is None:
            networks = ["nebula"]

        cron_job_doc = {
            "cron_job_id": 1,
            "cron_job_name": cron_job_name,
            "schedule": schedule,
            "env_vars": env_vars,
            "docker_image": docker_image,
            'running': running,
            'networks': networks,
            "volumes": volumes,
            "devices": devices,
            "privileged": privileged
        }

        collection = self._get_user_collection(uid, "cron_jobs")
        collection.document(cron_job_name).set(cron_job_doc)
        _, result = self.mongo_get_cron_job(cron_job_name, uid=uid)
        return result

    def mongo_list_cron_jobs(self, uid):
        collection = self._get_user_collection(uid, "cron_jobs")
        cron_jobs = []
        docs = collection.stream()
        for doc in docs:
            data = doc.to_dict()
            if 'cron_job_name' in data:
                cron_jobs.append(data['cron_job_name'])
        return cron_jobs

    def mongo_get_cron_job(self, cron_job_name, uid):
        collection = self._get_user_collection(uid, "cron_jobs")
        doc_ref = collection.document(cron_job_name)
        doc = doc_ref.get()

        if doc.exists:
            result = doc.to_dict()
            return True, result
        else:
            return False, None

    def mongo_update_cron_job_fields(self, cron_job_name, update_fields_dict, uid):
        collection = self._get_user_collection(uid, "cron_jobs")
        doc_ref = collection.document(cron_job_name)
        update_fields_dict['cron_job_id'] = firestore.Increment(1)
        doc_ref.update(update_fields_dict)

        _, result = self.mongo_get_cron_job(cron_job_name, uid=uid)
        return result

    def mongo_delete_cron_job(self, cron_job, uid):
        collection = self._get_user_collection(uid, "cron_jobs")
        doc_ref = collection.document(cron_job)
        doc_ref.delete()
        return {"deleted_count": 1}

    def mongo_check_cron_job_exists(self, cron_job, uid):
        result, _ = self.mongo_get_cron_job(cron_job, uid=uid)
        return result