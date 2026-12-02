import shlex

from prompt_toolkit.document import Document

from purchasing_automation.cli import Command, CommandResult
from purchasing_automation.cli.completion import CLICompleter

from tests.helpers import CLITestCase


class CompletionTests(CLITestCase):
    def setUp(self):
        super().setUp()

        class Select(Command):
            name = "select"

            def arguments(self):
                parser = super().arguments()
                parser.add_argument("--stores", "-s", nargs="+")
                parser.add_argument("--vendor", "-v")
                parser.add_argument("--mode", choices=["weekly", "monthly"])
                parser.add_argument("--dry-run", action="store_true")
                return parser

            def autocomplete(self, flag, text):
                if flag in {"--stores", "-s"}:
                    return ["Bakery", "Triphammer", "Collegetown"]
                if flag in {"--vendor", "-v"}:
                    return [("Hill & Markes", "Paper goods"), ("Farmer's Market", "Produce")]
                return []

            def command(self, args):
                return CommandResult.object(vars(self.arguments().parse_args(args)))

        self.cli.register_command(Select)
        self.completer = CLICompleter(self.cli)

    def suggestions(self, text):
        return [item.value for item in self.completer.suggestions(text)]

    def complete(self, text):
        completion = next(iter(self.completer.get_completions(Document(text), None)))
        completed = text[:len(text) + completion.start_position] + completion.text
        return shlex.split(completed)

    def test_commands_and_positional_help_complete(self):
        self.assertEqual(self.suggestions("SEL"), ["select"])
        self.assertIn("select", self.suggestions("help se"))
        self.assertEqual(self.suggestions("clear d"), ["details"])

    def test_flag_help_and_aliases_are_available(self):
        items = self.completer.suggestions("select --dr")
        self.assertEqual([item.value for item in items], ["--dry-run"])
        self.assertIn("--vendor", self.suggestions("select "))

    def test_single_value_completion_after_a_space(self):
        self.assertEqual(self.suggestions("select --vendor H"), ["Hill & Markes"])
        self.assertEqual(self.suggestions("select -v H"), ["Hill & Markes"])
        self.assertEqual(self.suggestions("select --mode "), ["monthly", "weekly"])

    def test_multi_value_completion_excludes_already_selected_names(self):
        self.assertEqual(self.suggestions("select --stores Bakery "), ["Collegetown", "Triphammer"])
        self.assertEqual(self.suggestions("select --stores Bakery T"), ["Triphammer"])

    def test_finished_flags_suppress_their_aliases(self):
        values = self.suggestions('select -v "Hill & Markes" ')
        self.assertNotIn("--vendor", values)
        self.assertNotIn("-v", values)
        self.assertIn("--mode", values)
        self.assertNotIn("--dry-run", self.suggestions("select --dry-run "))

    def test_partial_quoted_names_replace_the_whole_argument(self):
        for text in ['select --vendor "Hill & M', "select --vendor 'Hill & M"]:
            with self.subTest(text=text):
                self.assertEqual(self.complete(text), ["select", "--vendor", "Hill & Markes"])

    def test_apostrophes_and_inline_flag_values_round_trip(self):
        self.assertEqual(self.complete("select --vendor Far"), ["select", "--vendor", "Farmer's Market"])
        completed = self.complete("select --vendor=Hi")
        result = self.cli.execute(completed[0], completed[1:])
        self.assertEqual(result.payload["vendor"], "Hill & Markes")

    def test_end_of_options_stops_flag_suggestions(self):
        self.assertEqual(self.suggestions("select -- "), [])
