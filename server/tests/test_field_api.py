import tempfile
import unittest
from server import api, db


class FieldAPI(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = db.Database(folder.name + "/field.db")
        self.addCleanup(self.db.close)
        self.db.migrate()
        self.api = api.Api(self.db)
        self.users = []
        for name in ("alpha", "beta"):
            status, result = self.api.handle("POST", "/api/v1/auth/register", {
                "email": name + "@example.test", "password": "a long test password", "tenant_name": name})
            self.assertEqual(status, 201)
            self.users.append(result["data"])

    def call(self, path, body=None, who=0, expected=200):
        method = "GET" if body is None else "POST"
        if path == "equipment/E1":
            method = "PATCH"
        code, out = self.api.handle(method, "/api/v1/" + path,
                                    body, self.users[who]["token"])
        self.assertEqual(code, expected, out.get("error"))
        return out.get("data")

    def test_equipment_permissions_and_history(self):
        item = dict(equipment_id="E1", name="Pump", location="Depot")
        self.call("equipment", dict(item, latitude=True, longitude=0), expected=422)
        self.call("equipment", dict(item, actor="someone"), expected=201)
        self.call("equipment", item, expected=409)
        self.assertEqual(self.call("equipment", who=1), [])
        self.assertEqual(self.call("equipment/E1/history", who=1), [])
        self.call("equipment/E1", item, who=1, expected=404)
        self.call("equipment/E1", dict(item, latitude=3), expected=422)
        self.call("equipment/E1", dict(item, location="Site", latitude=0, longitude=0))
        history = self.call("equipment/E1/history")
        self.assertEqual([h["location"] for h in history], ["Depot", "Site"])
        self.assertEqual(history[-1]["changed_by"], self.users[0]["user"]["id"])
        with self.db.write_transaction() as c:
            c.execute("UPDATE users SET role='viewer' WHERE id=?", (self.users[0]["user"]["id"],))
        self.call("equipment/E1", item, expected=403)
        self.call("dependencies", {}, expected=403)

    def test_other_tenant_cannot_link_or_query_project(self):
        bid = self.api.handle("POST", "/api/v1/business", {"name":"Depot","purpose":"Manage inventory"},
                              self.users[0]["token"])[1]["data"]["business_id"]
        pid = self.call("business/" + bid + "/projects", dict(customer_name="Client", brief="Track equipment on site today.",
                                               idempotency_key="equipment"), expected=201)["project_id"]
        self.assertEqual(self.call("dependencies/projects", who=1), [])
        self.assertEqual(self.call("dependencies?project_id="+pid, who=1), [])
        edge = dict(project_id=pid, depends_on_project_id="other", relation_type="requires")
        self.call("dependencies", edge, who=1, expected=404)
        self.call("dependencies/remove", edge, who=1, expected=404)
