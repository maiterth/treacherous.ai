using System.Security.Cryptography;
using System.Text;
using Microsoft.AspNetCore.SignalR;
using Microsoft.AspNetCore.SignalR.Client;

// Reference client for treachery.online (ASP.NET Core SignalR, negotiate v1).
// Used to pin down the exact wire protocol against the .NET 10 server, e.g. through
// tools/wire_capture_proxy.py. Self-contained: prints raw JSON, no game types.
//
// Usage:
//   dotnet run -- <hubUrl> [username] [password]
//   e.g. dotnet run -- http://10.0.0.39:5000/gameHub test <password>

static string Sha256Hex(string input)
{
    var bytes = SHA256.HashData(Encoding.UTF8.GetBytes(input));
    var sb = new StringBuilder();
    foreach (var b in bytes) sb.Append(b.ToString("x2"));
    return sb.ToString();
}

var url = args.Length > 0 ? args[0] : "http://10.0.0.39:5000/gameHub";
var userName = args.Length > 1 ? args[1] : null;
var password = args.Length > 2 ? args[2] : null;

var connection = new HubConnectionBuilder()
    .WithUrl(url)
    .Build();

try
{
    Console.WriteLine($">> StartAsync {url}");
    await connection.StartAsync();
    Console.WriteLine($"<< Connected (state: {connection.State})");

    var info = await connection.InvokeAsync<object>("Connect");
    Console.WriteLine($"<< Connect: {System.Text.Json.JsonSerializer.Serialize(info)}");

    if (userName != null && password != null)
    {
        var hash = Sha256Hex(password);

        var create = await connection.InvokeAsync<object>("RequestCreateUser", userName, hash, $"{userName}@example.com", userName);
        Console.WriteLine($"<< RequestCreateUser: {System.Text.Json.JsonSerializer.Serialize(create)}");

        var createJson = System.Text.Json.JsonSerializer.Serialize(create);
        if (!createJson.Contains("UserNameExists"))
        {
            var login = await connection.InvokeAsync<object>("RequestLogin", 186, userName, hash);
            Console.WriteLine($"<< RequestLogin: {System.Text.Json.JsonSerializer.Serialize(login)}");
        }
    }
    else
    {
        var status = await connection.InvokeAsync<object>("RequestHeartbeat", "<token>", 3);
        Console.WriteLine($"<< RequestHeartbeat: {System.Text.Json.JsonSerializer.Serialize(status)}");
    }

    await connection.StopAsync();
    Console.WriteLine(">> Disconnected cleanly.");
}
catch (Exception ex)
{
    Console.WriteLine($"FAILED: {ex}");
    Environment.Exit(1);
}
