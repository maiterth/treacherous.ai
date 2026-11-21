using System.Text.Json;
using Treachery.Shared;
using TreacherousStateview;

public static class Program
{
    public static int Main(string[] args) => Run(args);

    public static int Run(string[] args)
    {
        string? statePath = null;
        string? participationPath = null;
        string? gameInfoPath = null;
        string? chatPath = null;
        int? user = null;

        for (var i = 0; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--participation":
                    participationPath = Value(args, ref i);
                    break;
                case "--user":
                    user = int.TryParse(Value(args, ref i), out var u) ? u : -1;
                    break;
                case "--gameinfo":
                    gameInfoPath = Value(args, ref i);
                    break;
                case "--chat":
                    chatPath = Value(args, ref i);
                    break;
                case "-h":
                case "--help":
                    PrintUsage();
                    return 0;
                default:
                    if (statePath is null) statePath = args[i];
                    else
                    {
                        Console.Error.WriteLine($"stateview: unexpected argument: {args[i]}");
                        PrintUsage();
                        return 2;
                    }
                    break;
            }
        }

        if (statePath is null || participationPath is null || user is null || user <= 0)
        {
            Console.Error.WriteLine("stateview: missing required arguments");
            PrintUsage();
            return 2;
        }

        try
        {
            var stateJson = File.ReadAllText(statePath);
            // Web options (case-insensitive): the client's dump writes the
            // hub-format (camelCase) participation; the server format is
            // PascalCase — both must work.
            var participation = JsonSerializer.Deserialize<Participation>(
                    File.ReadAllText(participationPath), ViewBuilder.Options)
                ?? throw new InvalidOperationException("participation file is empty");
            var gameInfo = gameInfoPath is null ? null : File.ReadAllText(gameInfoPath);
            var chat = chatPath is null ? null : File.ReadAllText(chatPath);

            var view = ViewBuilder.Build(stateJson, participation, user.Value, gameInfoJson: gameInfo, chatJsonl: chat);
            Console.WriteLine(JsonSerializer.Serialize(view, ViewBuilder.Options));
            return 0;
        }
        catch (Exception e)
        {
            Console.Error.WriteLine($"stateview error: {e.Message}");
            return 1;
        }
    }

    private static string Value(string[] args, ref int i)
    {
        if (i + 1 >= args.Length)
            throw new ArgumentException($"missing value for {args[i]}");
        return args[++i];
    }

    private static void PrintUsage()
    {
        Console.Error.WriteLine(
            "usage: stateview <state.json> --participation <participation.json> --user <userId>" +
            " [--gameinfo <gameinfo.json>] [--chat <chat.jsonl>]");
    }
}
