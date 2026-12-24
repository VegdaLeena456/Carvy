import unittest

from carvy.core.commands import SwitchCommand, parse_switch_command


class SwitchCommandTests(unittest.TestCase):
    def test_switches_provider(self):
        self.assertEqual(
            parse_switch_command("switch to local"),
            SwitchCommand(provider="ollama", model=""),
        )
        self.assertEqual(
            parse_switch_command("Please use Ollama model."),
            SwitchCommand(provider="ollama", model=""),
        )
        self.assertEqual(
            parse_switch_command("use openrouter"),
            SwitchCommand(provider="openrouter", model=""),
        )
        self.assertEqual(
            parse_switch_command("change to automatic"),
            SwitchCommand(provider="auto", model=""),
        )

    def test_switches_model(self):
        self.assertEqual(
            parse_switch_command("switch to openrouter model google/gemma-4-31b-it:free"),
            SwitchCommand(provider="openrouter", model="google/gemma-4-31b-it:free"),
        )
        self.assertEqual(
            parse_switch_command(
                "use model google/gemma-4-31b-it:free",
                openrouter_models=("google/gemma-4-31b-it:free",),
            ),
            SwitchCommand(provider="openrouter", model="google/gemma-4-31b-it:free"),
        )
        self.assertEqual(
            parse_switch_command("switch to model qwen3:8b"),
            SwitchCommand(provider="ollama", model="qwen3:8b"),
        )
        self.assertEqual(
            parse_switch_command("use hf.co/user/model"),
            SwitchCommand(provider="ollama", model="hf.co/user/model"),
        )

    def test_provider_model_to_auto_clears_model(self):
        self.assertEqual(
            parse_switch_command("use openrouter model automatic"),
            SwitchCommand(provider="openrouter", model=""),
        )

    def test_ignores_normal_prompts(self):
        for prompt in (
            "hello how are you",
            "switch off the lights",
            "can you use python for this?",
            "use local knowledge to answer",
            "",
        ):
            self.assertIsNone(parse_switch_command(prompt), prompt)


if __name__ == "__main__":
    unittest.main()
