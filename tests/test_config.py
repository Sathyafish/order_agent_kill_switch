from order_agent.config import Settings, load_dotenv


def test_defaults():
    s = Settings.from_env({})
    assert s.llm_api_key == "not-needed"
    assert s.request_token_ceiling == 1500 and s.max_agent_steps == 4
    assert s.key_token_budget == 6000 and s.global_token_budget == 50000


def test_env_overrides():
    s = Settings.from_env({"LLM_API_KEY": "secret", "KEY_TOKEN_BUDGET": "10"})
    assert s.llm_api_key == "secret" and s.key_token_budget == 10


def test_load_dotenv_does_not_override_existing(tmp_path):
    import os

    env = tmp_path / ".env"
    env.write_text("# c\nA_TEST_KEY=from_file\nB_TEST_KEY='quoted'\n")
    os.environ["A_TEST_KEY"] = "already"
    os.environ.pop("B_TEST_KEY", None)
    try:
        load_dotenv(str(env))
        assert os.environ["A_TEST_KEY"] == "already"
        assert os.environ["B_TEST_KEY"] == "quoted"
    finally:
        os.environ.pop("A_TEST_KEY", None)
        os.environ.pop("B_TEST_KEY", None)
