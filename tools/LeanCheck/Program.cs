// Offline price parity only. TradeForge has already checked the venue calendar.
using System.Text.Json;
using NodaTime;
using QuantConnect;
using QuantConnect.Data;
using QuantConnect.Data.Market;
using QuantConnect.Interfaces;
using QuantConnect.Orders;
using QuantConnect.Orders.Fills;
using QuantConnect.Securities;
using QuantConnect.Securities.Equity;

if (args is ["--raw"])
{
    RawReplay.Run();
    return;
}
if (args.Length != 0) throw new ArgumentException("Unknown replay mode");
var requests = JsonSerializer.Deserialize<Request[]>(Console.In.ReadToEnd())!;
var results = new List<object[]>();
foreach (var request in requests)
{
    var symbol = new Symbol(SecurityIdentifier.GenerateEquity(request.symbol, Market.India, false), request.symbol);
    var zone = DateTimeZone.Utc;
    var config = new SubscriptionDataConfig(typeof(TradeBar), symbol, Resolution.Minute, zone, zone,
        false, false, false, dataNormalizationMode: DataNormalizationMode.Raw);
    var equity = new Equity(SecurityExchangeHours.AlwaysOpen(zone), config, new Cash("INR", 0, 1),
        SymbolProperties.GetDefault("INR"), new CashBook(), new RegisteredSecurityDataTypesProvider());
    var start = DateTimeOffset.FromUnixTimeMilliseconds(request.bars[0][0]).UtcDateTime;
    var clock = new TimeKeeper(start, zone);
    equity.SetLocalTimeKeeper(clock.GetLocalTimeKeeper(zone));
    var model = new EquityFillModel();
    var provider = new Provider(config);
    foreach (var b in request.bars)
    {
        var time = DateTimeOffset.FromUnixTimeMilliseconds(b[0]).UtcDateTime;
        var end = time.AddMinutes(1);
        clock.SetUtcDateTime(end);
        equity.SetMarketPrice(new TradeBar(time, symbol, b[1]/100m, b[2]/100m, b[3]/100m, b[4]/100m, b[5]));
        if (!request.orders.TryGetValue(b[0]+60000, out var quantity)) continue;
        var order = new MarketOrder(symbol, quantity, end);
        var fill = model.Fill(new FillModelParameters(equity, order, provider, TimeSpan.FromMinutes(1),
            new Dictionary<Order,Security> { [order] = equity }, _ => {})).Single();
        if (fill.Status != OrderStatus.Filled || fill.FillQuantity != quantity)
            throw new InvalidDataException("Missing or partial market fill");
        results.Add([request.symbol, new DateTimeOffset(fill.UtcTime).ToUnixTimeMilliseconds(), (long)fill.FillQuantity,
                     (long)(fill.FillPrice*100)]);
    }
}
Console.WriteLine(JsonSerializer.Serialize(results));

record Request(string symbol, long[][] bars, Dictionary<long,int> orders);
class Provider(SubscriptionDataConfig config) : ISubscriptionDataConfigProvider
{
    public List<SubscriptionDataConfig> GetSubscriptionDataConfigs(Symbol symbol, bool includeInternalConfigs = false)
        => [config];
}
