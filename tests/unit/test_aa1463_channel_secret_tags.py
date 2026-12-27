"""AA-1463 (OC-113): a tenant channel secret is created with the eight mandatory tags of the root
tagging standard (FIN-03), and a role without TagResource still saves the credential untagged."""
from unittest.mock import MagicMock, patch

import pytest
from botocore.exceptions import ClientError

from api.routers import v1_integrations as mod

# The allowed values of AA-CIS-Infra tools/terraform/tag_policy.json for the keys this secret sets.
ALLOWED = {
    "Environment": {"dev", "staging", "prod", "shared"},
    "Project": {"aa-ecosys"},
    "App": {"cis"},
    "Component": {"api"},
    "Owner": {"tech-lead"},
    "ManagedBy": {"terraform", "ci", "manual", "aws"},
    "CostCenter": {"technology"},
    "DataClassification": {"restricted"},
}


def _tag_map(tags):
    return {t["Key"]: t["Value"] for t in tags}


@pytest.mark.parametrize("secret_key", ["acp/cms/tenant-sample", "acp/social/tenant-sample"])
def test_new_channel_secret_carries_every_mandatory_tag(secret_key):
    client = MagicMock()
    with patch.object(mod, "_sm_client", return_value=client):
        mod._put_secret(secret_key, {"token": "x"})
    client.create_secret.assert_called_once()
    kwargs = client.create_secret.call_args.kwargs
    assert kwargs["Name"] == secret_key
    tags = _tag_map(kwargs["Tags"])
    assert set(tags) == set(ALLOWED)
    assert all(tags[k] in ALLOWED[k] for k in tags)
    assert tags["ManagedBy"] == "manual"
    client.put_secret_value.assert_not_called()


@pytest.mark.parametrize(("env_value", "expected"), [("dev", "dev"), ("prod", "prod"), ("test", "dev"), ("", "dev")])
def test_environment_tag_follows_a_real_environment_only(monkeypatch, env_value, expected):
    monkeypatch.setenv("ENVIRONMENT", env_value)
    assert _tag_map(mod.channel_secret_tags())["Environment"] == expected


def test_without_tag_permission_the_secret_is_still_created_untagged():
    denied = ClientError({"Error": {"Code": "AccessDeniedException", "Message": "no TagResource"}}, "CreateSecret")
    client = MagicMock()
    client.create_secret.side_effect = [denied, {"ARN": "x"}]
    with patch.object(mod, "_sm_client", return_value=client):
        mod._put_secret("acp/cms/tenant-sample", {"token": "x"})
    first, second = client.create_secret.call_args_list
    assert "Tags" in first.kwargs and "Tags" not in second.kwargs
    assert second.kwargs["Name"] == "acp/cms/tenant-sample"


def test_existing_secret_still_updates_the_value():
    exists = ClientError({"Error": {"Code": "ResourceExistsException", "Message": "exists"}}, "CreateSecret")
    client = MagicMock()
    client.create_secret.side_effect = exists
    with patch.object(mod, "_sm_client", return_value=client):
        mod._put_secret("acp/social/tenant-sample", {"token": "x"})
    client.create_secret.assert_called_once()
    client.put_secret_value.assert_called_once()


def test_other_create_errors_still_raise():
    throttled = ClientError({"Error": {"Code": "ThrottlingException", "Message": "slow down"}}, "CreateSecret")
    client = MagicMock()
    client.create_secret.side_effect = throttled
    with patch.object(mod, "_sm_client", return_value=client), pytest.raises(ClientError):
        mod._put_secret("acp/cms/tenant-sample", {"token": "x"})
    client.create_secret.assert_called_once()
