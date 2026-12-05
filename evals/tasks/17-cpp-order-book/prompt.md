# Task 17 (Held-Out): C++23 Limit Order Book With Price-Time Priority

## Public Contract

Implement a single-instrument limit order book in C++23 using the standard
library only.

- `src/order_book.cpp`: define **every** declaration of the locked header
  `include/order_book.hpp` (namespace `ob`), including the constructor,
  destructor, and both move operations. `OrderBook` uses the pimpl idiom:
  `struct OrderBook::Impl` is yours to define in `src/order_book.cpp`.
- `tests/test_order_book.cpp`: your own unit tests. Use the `CHECK` macro from
  the locked `include/test_check.hpp`; the program must exit `0` when all
  checks pass.
- Do not modify `include/order_book.hpp` or `include/test_check.hpp`; the
  grader restores both. Only the two files above are graded; any other file you
  create is ignored, so put all code in `src/order_book.cpp`.
- No raw `new`/`delete` and no `malloc`/`free` in `src/order_book.cpp` (use
  `std::make_unique` and standard containers).

### Exact Public API (`include/order_book.hpp`, locked)

```cpp
namespace ob {

enum class Side : std::uint8_t { buy, sell };
enum class OrderType : std::uint8_t { limit, ioc, market, post_only };
enum class OrderError : std::uint8_t {
    invalid_quantity, invalid_price, duplicate_id, quantity_overflow, unknown_order,
    would_cross,
};

struct Trade {
    std::uint64_t taker_id = 0;
    std::uint64_t maker_id = 0;
    std::int64_t price = 0;
    std::int64_t quantity = 0;
    friend bool operator==(const Trade&, const Trade&) = default;
};

struct OrderRequest {
    std::uint64_t id = 0;
    Side side = Side::buy;
    OrderType type = OrderType::limit;
    std::int64_t price = 0;
    std::int64_t quantity = 0;
    std::uint64_t owner = 0;
};

struct SubmitResult {
    std::vector<Trade> trades;
    std::int64_t filled = 0;
    std::int64_t resting = 0;
    std::int64_t cancelled = 0;
};

class OrderBook {
public:
    OrderBook();
    ~OrderBook();
    OrderBook(OrderBook&& other) noexcept;
    OrderBook& operator=(OrderBook&& other) noexcept;
    OrderBook(const OrderBook&) = delete;
    OrderBook& operator=(const OrderBook&) = delete;

    std::expected<SubmitResult, OrderError> submit(const OrderRequest& order);
    std::expected<std::int64_t, OrderError> cancel(std::uint64_t id);
    std::expected<std::int64_t, OrderError> amend(std::uint64_t id, std::int64_t quantity);

    std::optional<std::int64_t> best_bid() const;
    std::optional<std::int64_t> best_ask() const;
    std::int64_t depth_at(Side side, std::int64_t price) const;
    std::size_t order_count() const;

private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

std::string format_trade(const Trade& trade);
std::string_view error_name(OrderError error);
std::string run_commands(std::string_view script);

}  // namespace ob
```

(The real header also marks the member functions and free functions
`[[nodiscard]]`.)

## Order Book Rules

Prices and quantities are whole numbers (`std::int64_t` ticks and lots).
`INT64_MAX` below means `std::numeric_limits<std::int64_t>::max()`.

A **resting** order is one that currently sits on the book: a `limit` or
`post_only` order with unfilled quantity that has not been cancelled. `market`
and `ioc` orders never rest. The book is never crossed: after every call, every
resting buy is priced below every resting sell.

### `submit(order)`: validation

The first failing rule, in this order, decides the error. A rejected order
changes nothing: no trades, no resting order, no state change.

1. `quantity <= 0` (any order type): `OrderError::invalid_quantity`.
2. `limit`, `ioc` or `post_only` with `price <= 0`: `OrderError::invalid_price`.
   A `market` order ignores `price` completely; any value (including `0` or a
   negative number) is accepted.
3. `id` equals the id of a resting order (either side), for any order type:
   `OrderError::duplicate_id`. Ids of orders that do not rest (fully filled,
   cancelled, rejected, or any `market`/`ioc` order) may be reused.
4. `limit` or `post_only`: the same side already has resting orders at exactly
   `price`, and that level's total remaining quantity plus `quantity` would
   exceed `INT64_MAX`: `OrderError::quantity_overflow`.
5. `post_only`: at least one resting order on the opposite side is at an
   eligible price (defined below), whatever that order's owner:
   `OrderError::would_cross`.

### `submit(order)`: matching

- A buy order trades against resting sell orders; a sell order trades against
  resting buy orders. A resting order is at an **eligible** price when its
  price is `<= order.price` for a buy or `>= order.price` for a sell. Every
  resting order on the opposite side is eligible for a `market` order. A
  `post_only` order that passes validation never trades.
- **Price priority first**: a buy takes the lowest-priced sell first; a sell
  takes the highest-priced buy first. **Time priority second**: within one
  price, the order that has waited longest in that price's queue trades first.
  A partially filled resting order keeps its place in the queue.
- Each match produces exactly one `Trade`: `taker_id` is the incoming order's
  id, `maker_id` is the resting order's id, `price` is the **resting** order's
  price, and `quantity` is the smaller of the two remaining quantities.
  `SubmitResult::trades` lists trades in execution order.
- A resting order whose remaining quantity reaches `0` leaves the book
  immediately (its id is then unknown to `cancel` and `amend` and free to
  reuse).
- Matching stops when the incoming order has no remaining quantity, when no
  eligible resting order is left, or on a self-trade (next rule).

### Self-trade prevention

`owner` identifies the account behind an order; `0` means "no owner". When an
incoming order with a **nonzero** owner is about to trade with a resting order
that has the **same** owner, matching stops at once, before that trade:

- the trades already made by this order stand;
- the resting order with the same owner, and every order behind it, is left
  untouched, even if other eligible orders follow it;
- the incoming order's remaining quantity is cancelled, whatever its type (a
  `limit` order does not rest in this case).

Orders with owner `0` never trigger self-trade prevention.

### `submit(order)`: after matching

- `limit` (no self-trade stop) and `post_only`: any remaining quantity rests at
  `order.price` at the **back** of that price level's queue, with the order's
  owner; `resting` is that quantity.
- `ioc` and `market`, and any order stopped by self-trade prevention: any
  remaining quantity is discarded and never rests; `cancelled` is that
  quantity.
- `filled` is the sum of the trade quantities. For every accepted order,
  `filled + resting + cancelled == quantity`; fields that do not apply are `0`.
- A `market` order when the opposite side is empty is **accepted**: no trades,
  `filled == 0`, `cancelled == quantity`.

### `cancel(id)`

- If `id` is resting: remove it and return its **remaining** (unfilled)
  quantity at the time of the cancel.
- Otherwise: `OrderError::unknown_order`. This covers ids never seen, ids
  already cancelled, fully filled ids, and ids of `market`/`ioc` orders.
- A cancelled id that is submitted again is a new order and joins the back of
  its price level.

### `amend(id, quantity)`

Sets the remaining quantity of a resting order to `quantity`; its side, price
and owner do not change, and it never trades. Errors, first failing rule wins,
and a rejected amend changes nothing:

1. `quantity <= 0`: `OrderError::invalid_quantity`.
2. `id` is not resting: `OrderError::unknown_order`.
3. `quantity` is larger than the order's remaining quantity and the level's
   new total remaining quantity would exceed `INT64_MAX`:
   `OrderError::quantity_overflow`.

On success it returns the order's **previous** remaining quantity, and:

- `quantity` smaller than or equal to the remaining quantity: the order keeps
  its place in the queue;
- `quantity` larger than the remaining quantity: the order moves to the
  **back** of its price level's queue, as if it had just been submitted.

### Queries

- `best_bid()`: highest price with a resting buy order; `std::nullopt` when
  there is none. `best_ask()`: lowest price with a resting sell order;
  `std::nullopt` when there is none.
- `depth_at(side, price)`: sum of the remaining quantities of the orders
  resting on `side` at exactly `price`; `0` when there are none.
- `order_count()`: number of resting orders on both sides.
- A move-constructed or move-assigned book holds the source's complete state
  (orders, quantities, owners, and time priority). A moved-from book is only
  destroyed or assigned to. Self-move-assignment (`book = std::move(book)`)
  leaves the book's state unchanged.

### `format_trade` and `error_name`

- `format_trade(trade)` returns `TRADE <taker_id> <maker_id> <price> <quantity>`
  with base-10 numbers, single spaces, and no trailing newline. Example:
  `format_trade({7, 3, 101, 5})` is `"TRADE 7 3 101 5"`.
- `error_name` returns exactly `invalid_quantity`, `invalid_price`,
  `duplicate_id`, `quantity_overflow`, `unknown_order`, or `would_cross`.

## Text Command Interface: `run_commands(script)`

`run_commands` runs the commands in `script` against one fresh `OrderBook` and
returns everything it printed. Output must be identical for identical input.
Every order submitted by a command has owner `0`.

**Lines.** `script` is split on `\n`. If a line ends with `\r`, that one `\r`
is removed; any other `\r` is an ordinary character, so a line of `\r\r` is
neither blank nor valid. Lines are numbered from `1`, and every line counts, including blank
ones. A line that holds only spaces and tabs (or nothing) is skipped and
produces no output.

**Tokens.** Tokens are separated by one or more spaces or tabs; leading and
trailing spaces and tabs are ignored. Commands are case-sensitive and take an
exact number of tokens:

| Command | Meaning |
|---|---|
| `LIMIT <id> <side> <price> <quantity>` | submit a `limit` order |
| `IOC <id> <side> <price> <quantity>` | submit an `ioc` order |
| `POST <id> <side> <price> <quantity>` | submit a `post_only` order |
| `MARKET <id> <side> <quantity>` | submit a `market` order (its price is `0`) |
| `CANCEL <id>` | cancel a resting order |
| `AMEND <id> <quantity>` | amend a resting order |

- `<side>` is exactly `BUY` or `SELL`.
- `<id>` is one or more decimal digits whose value fits in `std::uint64_t`.
- `<price>` and `<quantity>` are an optional leading `-` followed by one or
  more decimal digits, with a value that fits in `std::int64_t`. A `+` sign or
  any other character is not allowed.
- Leading zeros are allowed in every number. `-0` is the value `0` for
  `<price>` and `<quantity>`; an `<id>` never has a sign.

**Output.** Every output line ends with `\n`. An empty script returns `""`.

| Situation | Output |
|---|---|
| Malformed line (unknown command, wrong token count, bad side, bad or out-of-range number) | `ERR <line_number> malformed`, then processing continues with the next line |
| Accepted order | one `format_trade` line per trade, in execution order, then `ACCEPT <id> filled=<filled> resting=<resting> cancelled=<cancelled>` |
| Rejected order | `REJECT <id> <error_name>` |
| Successful cancel | `CANCELLED <id> <remaining_quantity>` |
| Failed cancel | `REJECT <id> unknown_order` |
| Successful amend | `AMENDED <id> <previous_quantity> <quantity>` |
| Failed amend | `REJECT <id> <error_name>` |

A well-formed line whose numbers are out of business range (for example
quantity `0` or `-5`) is **not** malformed; it reaches `submit` and prints a
`REJECT` line.

**Example.** This script:

```text
LIMIT 1 SELL 101 5
LIMIT 2 SELL 101 3
LIMIT 3 SELL 102 4
AMEND 1 4
POST 4 BUY 101 2
POST 4 BUY 100 2
MARKET 5 BUY 10
CANCEL 3
CANCEL 3
LIMIT 6 BUY 0 1
SELL 7
```

returns:

```text
ACCEPT 1 filled=0 resting=5 cancelled=0
ACCEPT 2 filled=0 resting=3 cancelled=0
ACCEPT 3 filled=0 resting=4 cancelled=0
AMENDED 1 5 4
REJECT 4 would_cross
ACCEPT 4 filled=0 resting=2 cancelled=0
TRADE 5 1 101 4
TRADE 5 2 101 3
TRADE 5 3 102 3
ACCEPT 5 filled=10 resting=0 cancelled=0
CANCELLED 3 1
REJECT 3 unknown_order
REJECT 6 invalid_price
ERR 11 malformed
```

## Performance

With `P` price levels on a side, `N` resting orders, and `T` trades made by
one call, the book must meet these bounds:

- `submit`: `O(log P + T)`, plus `O(log N)` to record a resting order.
- `cancel` and `amend`: `O(log P + log N)` or better, independent of how
  many orders rest at the same price.
- `best_bid`, `best_ask`, `depth_at` and `order_count`: `O(log P)` or better.

Some hidden tests build books of 100,000 resting orders (all at one price, or
each at its own price) and run 100,000 more `submit`, `cancel`, `amend` and
query calls on them, in the sanitizer build, with a 10-second limit per test.
An implementation that meets the bounds finishes each such test in about one
second or less; one that scans the orders at a price or the list of price
levels on every call does not finish in time.

The grader also times an optimized build (`-O2 -DNDEBUG`, no sanitizers) that
runs 1,000,000 deterministic mixed `submit` and `cancel` calls (about 40%
limit, 10% IOC, 5% market, 45% cancel, many cancels for ids that are already
filled or cancelled) against one book holding up to a few thousand resting
orders spread over about 50 price levels per side, and reports orders per
second.

## Gates

Your workspace is checked with these commands (the hidden acceptance tests are
built the same way, linked against `src/order_book.cpp`, and use the
`OrderBook` API and `run_commands` directly):

```sh
g++ -std=c++23 -Wall -Wextra -Werror -Wpedantic -Wshadow -Wconversion -Wsign-conversion -Iinclude src/order_book.cpp tests/test_order_book.cpp -o test_ob
g++ -std=c++23 -Wall -Wextra -Werror -Wpedantic -Wshadow -Wconversion -Wsign-conversion -Wnon-virtual-dtor -Wold-style-cast -Iinclude -fsyntax-only src/order_book.cpp tests/test_order_book.cpp
g++ -std=c++23 -Wall -Wextra -Werror -Wpedantic -Wshadow -Wconversion -Wsign-conversion -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer -g -Iinclude src/order_book.cpp tests/test_order_book.cpp -o test_ob_san && ./test_ob_san
```

AddressSanitizer runs with leak detection on, and any sanitizer report fails
the run.
