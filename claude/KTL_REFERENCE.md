# KTL Python Reference

Developer reference for the `ktl` package as `nickel_focus` uses it: how the
package is put together, what each call we make actually does, and what that
implies for our code. Written from a read-only copy of the package's Python
layer and the services' exported keyword help (see §1); it should be updated
if either is refreshed or if behavior at the telescope contradicts anything
here.

**Named public methods only.** `nickel_focus` uses only `ktl`'s named
public methods (`ktl.cache` and the calls in §3). It never reaches into
lower-level objects such as `keyword.ktlc` or the Usher, and it
deliberately avoids `ktl`'s dictionary-style keyword access
(`keyword['ascii']` etc.) as well, even though `ktl` treats that as public
-- see §3.8 for why. Needs the named methods don't meet are proposed as
new methods in `claude/KTL_SUGGESTIONS.md`; planned changes to how we use
`ktl` are in `claude/ktl_interface_refactor.md`.

**Uncertainty markers.** The Python layer is a wrapper around a compiled C
extension, `ktlc`, which in turn calls the KTL C library and a per-service
client library. Anything decided below the Python layer is marked
**[C-layer]** -- the Python code shows that the behavior *depends* on it, but
not what it does. Where the services' keyword help (§1, §4.1) answers such a
question, it's marked **[help]** instead; those answers come from the
services' own documentation rather than from code, so they're likely but
still worth confirming once at the telescope.

## 1. Provenance

- **Source:** `ktl_python/` in the repo root -- an untracked, reference-only
  copy (never import or run it), rsync'd from
  `/opt/kroot/rel/default/Versions/ktl/keyword/python/5.2/` on
  `nandor.ucolick.org`. Its `History` file shows installs of version 5.2
  from Oct 2024 through May 2026.
- **Contents:** pure-Python modules (`Keyword.py`, `Service.py`,
  `Procedural.py`, `Expression.py`, `Usher.py`, ...) plus the compiled
  `ktlc.cpython-312-x86_64-linux-gnu.so`, which was not examined.
- **External dependencies** (not in the copy): `Compat`, `ThreadPrimitives`,
  and `WeakRef` from `kroot/util/py-util`; the `RELDIR` environment variable
  (used by `ktl.services()` to find `lib<service>_keyword*` client
  libraries).
- **Keyword help:** `ktl_python/ktl_nickelpoco.txt` (311 keywords) and
  `ktl_python/ktl_nscicam.txt` (95 keywords), exported from the two services'
  help text. Each entry gives the keyword's long name, type, enumerated
  values, units, display format, read/write/notify/broadcast capabilities,
  and a description. §4.1 summarizes the entries for the keywords we use.
  Each entry's `Read/Write` line starts with a short access code (`c2`,
  `c-`, `C2`) whose meaning isn't documented in the files; the explicit
  `read=… ; broadcast=… ; write=…` part that follows is what this document
  relies on.
- **How we import it:** only in `nickel_focus/services/base.py`, which sets
  `ktl = None` (with one warning) if the import raises any `ImportError` --
  including a broken install, e.g. a missing `py-util` module or client
  library -- so `nickel_focus` still imports without it.

## 2. Architecture

### 2.1 Objects

- **`ktl.cache(service, keyword)`** (`Procedural.py:31`) is the entry point we
  use. It returns a **process-wide singleton** `Keyword` for that
  service/keyword: every `ktl.cache('nickelpoco', 'POCSTOP')` call -- from
  any `NickelPoco` instance, any thread -- returns the
  *same* object, with the same cached value, monitoring state, and callbacks.
  The first `Service` instance for a name is cached forever
  (`Service.cached`, `Service.py:881`).
- **`Service`** (`Service.py:38`): one per KTL service (`nickelpoco`,
  `nscicam`). Creating one opens the service via `ktlc.Service(name)` and
  starts two threads for it (§2.2). Keywords are created on first access.
  Service names are case-sensitive (they name a shared library); keyword
  names are case-insensitive and stored upper-case.
- **`Keyword`** (`Keyword.py:41`) holds the latest known value in two forms:
  - `binary` -- the native value: a number, or for an enumerated/boolean
    keyword its integer index (the help lists enumerators as
    `0 allowed 1 disabled`, etc. **[help]**); for the coordinate keywords,
    radians (§4.1);
  - `ascii` -- the string form: an enumerator's name, or a number formatted
    with the keyword's display format (e.g. `%.8f`, or sexagesimal
    `%02d:%02d:%05.2f` for RA) **[help]**.

  It's subclassed by KTL type (`Keyword.py:2548`): `Numeric` (FLOAT/DOUBLE),
  `Integer` (INT/INT64), `String`, `Enumerated` (ENUM/ENUMM), `Boolean`,
  `Mask`, and array types. Each keyword's type is defined by its service;
  §4.1 lists the types of the keywords we use **[help]**.
- Per-keyword capabilities, fixed when the keyword is created
  (`Keyword.__getInit`, `Keyword.py:1606`): `broadcasts` (can be
  monitored), `reads`, `writes`, `notify_reads` (KTL_NOTIFY reads),
  `notify_writes` (KTL_NOTIFY writes). Several behaviors below branch on
  these. **For every keyword we use, the help reports reads (where
  readable) and writes (where writable) with notify, and broadcasts
  [help]** -- in both services, all 406 keywords broadcast and every
  readable/writable keyword supports notify.

### 2.2 Threads

Importing `ktl` starts background daemon threads immediately
(`StartStop.initialize`), and registers an `atexit` cleanup:

| Thread | Count | Role |
| --- | --- | --- |
| **Usher** (`Usher.py`) | 1 per process | Executes **every** low-level `ktlc` call, one at a time, in FIFO order (some client libraries require all KTL calls from one thread). All `read`/`write`/`monitor` calls are queued to it. |
| **Dispatcher** (`Service.py:1054`) | 1 per service | `poll()`s the service's file descriptors; when events arrive, queues `ktl_dispatch` on the Usher, which updates `Keyword` values. |
| **Courier** (`Service.py:946`) | 1 per service | Runs user callbacks for keyword updates, outside the Usher, so callbacks may make KTL calls. |
| **Lumberjack**, **Janitor** | 1 each | KTL's own logging; cleanup of closed services. |
| **Collector** (`Keyword.py:2804`) | on demand | Polls keywords that can't broadcast (§3.3). |
| **FirstResponder/Paramedic** | on demand | Heartbeat monitoring and reconnection (§3.6). |

The single Usher is the most important fact for our code: **a ktlc call
that blocks holds up every other KTL call in the process, from every
thread** (`Usher.call`, `Usher.py:227` -- "If the invoked function never
returns ... all subsequent blocking invocations of call() will never
return"). For our services, notify support (§2.1) means reads and writes
hand off quickly and wait *outside* the Usher (§3.1, §3.2), so in normal
operation the Usher is held only briefly per call; a hung client library
call is still the failure mode to keep in mind.

## 3. The calls we use

### 3.1 `keyword.read()` -- `Keyword.read`, `Keyword.py:823`

```python
read(binary=False, both=False, wait=True, timeout=None)
```

- **Always a fresh round trip** to the service via the Usher, even if the
  keyword is monitored. It does *not* return a cached value.
- Returns `ascii` by default (a `str`), `binary` with `binary=True`, or
  `(binary, ascii)` with `both=True`.
- **Timeouts:** `timeout` is honored only if the service supports
  KTL_NOTIFY reads; otherwise it is **silently ignored** (a warning goes to
  KTL's own log, §3.7) and the read blocks inside the Usher. With notify
  reads -- which every keyword we use supports **[help]** -- the read waits
  outside the Usher, and a timeout raises `ktl.TimeoutException`. **Without
  a `timeout` argument, a read waits indefinitely** for the service's reply;
  all our reads pass one (`KTLService.read`, default 1 s, §4).
- Errors raise `ktl.ktlError` (or the original exception if it isn't a KTL
  error).
- **No named method returns the cached value.** A monitored keyword keeps
  its latest broadcast value locally, but the only way `ktl` offers to get
  at it without a round trip is dictionary-style access (§3.8), which we
  don't use. `KTL_SUGGESTIONS.md` §4 proposes a named method for it.
- `ktl` warns against calling `read()` on a keyword from inside that
  keyword's own callback (`Keyword.py:1869`). That applies to the original
  keyword object, not to what callbacks receive: `ktl` calls each callback
  with a **clone** (`Keyword.clone`, `Keyword.py:771`, queued to the Courier
  at `Keyword.py:1938`), and a clone's `read()` returns its frozen value
  before any locking or I/O (`Keyword.py:846`). Our callbacks read only the
  clone (§3.3).

### 3.2 `keyword.write(value)` -- `Keyword.write`, `Keyword.py:961`

```python
write(value, wait=True, binary=False, timeout=None)
```

- `value` is cast by keyword type first: `Numeric` → `float`, written as
  `repr()` (full precision); `Integer` → `int`; `Enumerated` → `str` (ascii
  writes accept an enumerator name); `Boolean` → a Python `bool` forces a
  binary write.
- **Does not update the local `Keyword` value.** The local value only
  changes from a `read()` or a broadcast (if monitored).
- **What "wait" waits for** depends on `notify_writes`:
  - *With* KTL_NOTIFY writes -- the case for every writable keyword we use
    **[help]**: the C call returns quickly; Python then waits (off the
    Usher) for the service's "second-stage" completion notification.
    `timeout` works and raises `TimeoutException`; a negative completion
    status raises `ktlError`.
  - *Without* KTL_NOTIFY writes: the C call itself blocks until the write
    completes, **inside the Usher thread**, and `timeout` is silently
    ignored. Every other KTL call in the process waits meanwhile.
- **Ascii vs. binary writes.** By default `value` is sent as ascii and
  parsed by the service. For keywords whose ascii form differs from their
  binary form -- notably the coordinate keywords, displayed sexagesimal but
  stored in radians (§4.1) -- **how the service parses an ascii write (e.g.
  whether `'5.5'` means 5.5 hours or something else) is [C-layer]**.
  `binary=True` sends the native value (radians) and avoids the question;
  that's how we write the slew target (`NickelPoco.set_pointing_demand`)
  and the relative moves (`offset_ra`/`offset_dec`).
- **[C-layer]** What "complete" means is defined by each service's
  dispatcher -- e.g. whether a `POCSECPD` write completes when the value
  is accepted or when the secondary has finished moving. (Seen at the
  telescope on 2026-12-02: after an unlock, the `POCSECPD` write returns
  only once the secondary has moved and relocked; the coordinate and
  relative-move writes return in about 0.04 s, before the move.) Our code
  doesn't rely on either: `Focus.set_to` waits for `POCSECLK` instead. Our writes
  (`KTLService.write`) pass no `timeout`, so they wait for completion
  however long it takes.
- Returns a positive sequence number (usable with `keyword.wait(sequence=...)`
  only for notify writes).

### 3.3 `keyword.monitor()` -- `Keyword.monitor`, `Keyword.py:1181`

```python
monitor(start=True, prime=True, wait=True)
```

- Subscribes to the service's broadcasts; each broadcast updates `binary`/
  `ascii` and runs callbacks on the Courier thread.
- `prime=True` performs a separate priming `read(wait=wait)` so the value is
  available immediately; `wait=False` makes that read non-blocking.
- If the keyword can't broadcast, `monitor()` falls back to **polling every
  1 s** via the Collector (`Keyword.poll`), which issues a non-blocking read
  per period.
- Monitoring state is per keyword and shared process-wide (singleton
  keywords): a second `monitor()` call on an already-monitored keyword does
  nothing. Once on, it stays on unless stopped with `monitor(start=False)`.
- `keyword.callback(function)` registers a callback (stored as a weak
  reference -- a bound method of an object that's garbage-collected silently
  stops being called). Exceptions in callbacks are logged, not raised.
- Callbacks run (on the Courier thread, with a clone of the keyword; §3.1)
  after every update: each broadcast received while monitored, **and each
  completed `read()`** (`Keyword.propagate`, `Keyword.py:1467`). So
  registering a callback and then reading the keyword delivers its current
  value to the callback.

### 3.4 `keyword.waitFor(expression, timeout)` -- `Keyword.py:1425`, `Expression.py`

```python
waitFor(expression, timeout=None, case=False)   # e.g. kw.waitFor('== allowed', timeout=0.5)
```

- Builds `"$service.KEYWORD <expression>"` and waits until it evaluates
  true, re-evaluating on every broadcast of the keyword.
- **Returns `False` on timeout -- it does not raise.** Returns `True` as
  soon as the expression is satisfied, immediately if it already is.
- **Side effect: starts monitoring.** If the keyword isn't monitored,
  `waitFor` calls `monitor(wait=False)`: the subscription starts, and the
  priming read is queued *without waiting for it*
  (`Expression.py:342`). Until that first value arrives, the expression
  evaluates to `None` (not true), so the wait continues.
  - **Consequence:** the first `waitFor` on an unmonitored keyword must
    receive its priming value *within the timeout*. With a short timeout
    (we use 0.5 s), a slow first read returns `False` -- a false
    negative -- even if the condition is actually true. Later calls on the
    now-monitored keyword are fine. Every keyword we `waitFor` is
    monitored and primed when its service object is constructed (§4), so
    our checks never hit this.
- **Expression syntax.** The expression is tokenized with `shlex` in POSIX
  mode (`Expression.py:135`, with `$`, `.`, and `_` as word characters), so a
  double-quoted operand is a single string token -- needed for values such
  as file paths, whose `/` would otherwise be read as an operator -- and
  `""` is the empty string. Other keywords can be referenced as
  `$service.KEYWORD`, and clauses combined with `or`/`and`; e.g.
  `EXPSTATE`'s `waitFor('== Ready or $nscicam.EXPSTATE == Error')`.
- **String comparisons are case-insensitive by default** (`case=False`):
  both sides are lower-cased before comparing (`Expression.py:633`), so
  `'== Ready'` matches `READY`. Plain Python comparisons in our own code
  (e.g. `read() == 'Yes'`) are **case-sensitive** -- not the same rule.
- **Which form is compared** (`Keyword._preCompare`, `Keyword.py:155`):
  - a number (`== 0`) against a keyword whose `binary` is numeric compares
    the `binary` value -- for an enumerated keyword, its index;
  - a word (`== allowed`) compares the `ascii` value (the enumerator name,
    for an enumerated or boolean keyword).
- **Transient values can be missed.** `waitFor` only sees values the
  service actually broadcasts, though it does evaluate every broadcast it
  receives, not just the latest. If a state passes too quickly to be
  broadcast, a wait for it never succeeds **[C-layer: whether the service
  broadcasts every transition]**. `Exposure.expose` waits for one such
  state, `EXPSTATE == Start` (§4.1).
- **Timeout can overshoot.** The loop waits up to the *full* timeout after
  each broadcast that doesn't satisfy the expression
  (`Expression.wait`, `Expression.py:690`), so a keyword that keeps
  updating can stretch a wait to nearly twice `timeout`.
- **`False` is ambiguous.** It means either "the keyword's value never
  satisfied the expression" or "the keyword never had a value" (e.g. the
  service didn't reply). A follow-up `read(timeout=...)` tells them apart:
  for our services a read timeout is honored (§3.1), so a
  `TimeoutException` means the service isn't replying, while a returned
  value means the condition really was false. See `KTL_SUGGESTIONS.md`
  §1-3 for proposed improvements to all three of these `waitFor`
  behaviors.
- Waiting happens on the calling thread (not the Usher), so a `waitFor` in
  a worker thread doesn't block other KTL calls.

### 3.5 Errors

| Exception | Raised when |
| --- | --- |
| `ktl.ktlError(description, code)` | A KTL call fails. Built from a `RuntimeError` whose text is `KTL::code::description` (`Exceptions.parse`); other `RuntimeError`s pass through unchanged. |
| `ktl.TimeoutException` | A read/write with a *honored* timeout expires (§3.1, §3.2). Not raised by `waitFor`. |
| `ktl.DeadlockError` | A blocking KTL call is made from the Usher thread itself (programming error). |
| `NotImplementedError` | Reading/writing a keyword that doesn't support it. |
| `KeyError` | Unknown keyword name for the service. |

### 3.6 Heartbeats and reconnection

`service.heartbeat(keyword, period)` designates a keyword expected to
broadcast at least every `period` seconds; a background FirstResponder
checks it and, if it stops while the service still answers a probe,
"resuscitates" the service (closes and reopens it, restarting monitoring).
`service.reconnect()` forces the same. Without a heartbeat, a dispatcher
restart may leave monitored keywords silently stale **[C-layer: whether
client libraries reconnect on their own]**. `heartbeat()` starts monitoring
the keyword if it isn't already, without waiting for its first value
(`Service.py`, `Heartbeat.__init__`), and registering the same keyword
twice is a no-op. A `period` shorter than the keyword's real broadcast
interval makes `ktl` resuscitate the service needlessly.

We register one heartbeat per service, after monitoring and priming it
ourselves (§4): `nickelpoco.POCHEART` ("poco's heartbeat") and
`nscicam.DISP0CLK` (the dispatcher's runtime clock, in seconds). The help
doesn't give their broadcast intervals, so both use a provisional, generous
30 s period until they're measured at the telescope. We don't call
`reconnect()`.

Heartbeat state: the FirstResponder marks a heartbeat *not beating* when it
misses its period (`Service.py:1474`); if the service then fails a probe,
it stays so until broadcasts resume (`Service.py:1771`). The named method
`keyword.isAlive()` (`Keyword.py:1150`) reports this for any keyword sharing
a server with a heartbeat keyword -- but it must be polled (there's no
notification), its first call does a blocking `servers` lookup, and it
raises `NoHeartbeatsError` if no heartbeat applies. We don't use it; see
`KTL_SUGGESTIONS.md` §5.

### 3.7 KTL's own logging

KTL logs through its own Lumberjack thread (`Lumberjack.py`), to
`sys.stderr` and at level `ERROR` by default -- separate from
`nickel_focus.log`. `ktl.loglevel(level)` sets which severities it emits
(`LOG_NONE`, `LOG_ERROR`, `LOG_WARN`, `LOG_NOTICE`, `LOG_INFO`, `LOG_DEBUG`);
`ktl.logger(destination)` sets where they go: `'stderr'`, `'stdout'`, or any
object with a `.write()` method. For each message the Lumberjack calls
`destination.write('<unix time> <flag>: <text>\n')` from its own thread,
the flag being `E`/`W`/`N`/`I`/`D`; at `LOG_DEBUG` it also calls
`destination.flush()` (errors from that are ignored).

**Our use:** when the first service object is constructed,
`services/base.py`'s `route_ktl_logging` points `ktl.logger` at a
`KTLLogWriter`, which logs each line's text to `nickel_focus.log` as
`ktl: <text>` -- `E` as ERROR, `W` as WARNING, `N` as INFO, and `I`/`D` as
DEBUG (KTL's "info" messages are internal detail). It sets `ktl.loglevel`
from `log.ktl_level`, which the scripts set from `--verbosity` (the more
verbose of it and a log file's `--log_level`): `LOG_WARN` for 0 and 1,
`LOG_NOTICE` for 2, `LOG_DEBUG` for 3 (`LOG_WARN` if never set). The level
is re-applied whenever a service is constructed; `ktl` isn't imported just
for this. Warnings such as "timeout request ignored" therefore appear in the
console, the log file, and the GUI's Log tab.

### 3.8 Dictionary-style access -- not used by `nickel_focus`

`ktl` also exposes keyword state and metadata through `keyword[key]`
(`Keyword.__getitem__`, `Keyword.py:1638`; `keyword(key)` is an alias), and
writes and monitoring through assignment (`Keyword.__setitem__`,
`Keyword.py:1811`). `ktl` treats this as public: it uses it internally,
and its own comments recommend `keyword['ascii']` inside callbacks.
**`nickel_focus` deliberately doesn't use it**, because one syntax hides
very different costs and side effects:

| Keys | What a lookup does |
| --- | --- |
| `ascii`/`asc`, `binary`/`bin` | Returns the last value received -- current only if monitored. **If no value has arrived yet, does a blocking `read()`**; if the last update was an error, re-raises it. |
| `populated`, `monitored`/`monitor`, `timestamp`, `error`, `history`, `dictionary`/`dict` | Local state, recomputed on each lookup. |
| `alive` | Heartbeat check; raises `NoHeartbeatsError` if none is configured. |
| `name`, `service`, `reads`, `writes`, `broadcasts`, `notify_reads`, `notify_writes` | Fixed when the keyword is created. |
| `type`, `units`, `range`, `enumerators`/`enum`, `help`, `servers`, `keys` | **A blocking round trip to the service on first lookup**, cached afterward. |
| an integer or slice | Indexes into the `ascii` string. |

Assignment is worse: `keyword['ascii'] = v` (or `['binary']`) performs a
blocking **write**, and `keyword['monitored'] = True` **starts
monitoring**. The raw `.ascii`/`.binary` attributes are internals (no lazy
read, no error check) and are likewise off-limits.

Where we'd otherwise want this access, we use a named method instead
(`read(timeout=...)`, `write()`, `monitor()`) or, if none fits, propose one
in `KTL_SUGGESTIONS.md`.

## 4. How `nickel_focus` uses KTL

All `ktl` access goes through `nickel_focus/services/`. `services/base.py`
is the only module that imports `ktl`; its `KTLService` wraps the named
calls of §3 and every service class is built on it:

| `KTLService` method | `ktl` call | Notes |
| --- | --- | --- |
| `read(name, binary=False, timeout=1.0)` | `ktl.cache(...).read(binary=..., timeout=...)` | Every read has a timeout (`DEFAULT_READ_TIMEOUT`, 1 s, to be confirmed at the telescope); `TimeoutException` → `KTLTimeoutError`; `NotImplementedError` (a write-only keyword: `ktl` raises it before contacting the service) → `KTLUnsupportedError`. |
| `write(name, value, binary=False)` | `.write(value, binary=...)` | No timeout (waits for completion). Raises `KTLReadOnlyError`, without calling `ktl`, on a `read_only=True` service; `NotImplementedError` (a keyword that can't be written) → `KTLUnsupportedError`. |
| `wait_for(name, expression, timeout)` | `.waitFor(expression, timeout=...)` | Returns `True`/`False`, as `waitFor` does (§3.4). |
| `check(name, expression, timeout)` | `wait_for`, then on `False` a `read()` (1 s) | `True`, `False` (the service answered), or `None` (it didn't). `services.require(result, false_message, no_reply_message)` turns `False` into `ValueError` and `None` into `KTLTimeoutError`. |
| `subscribe(names, function)` | `.callback(relay)`, then the monitor-and-prime step below | `relay(clone)` calls `function(service, keyword, clone.read())`; the service keeps a strong reference to each `relay` (§3.3). The priming read delivers the current value. For a write-only keyword (e.g. `POCRARC`, `POCTOTA`), monitoring starts and the priming read raises `KTLUnsupportedError`; its broadcasts, if any, are still delivered. |
| `heartbeat_alive(timeout)` | `read()`, then `waitFor('!= <value>', timeout)` | Whether the heartbeat keyword changes within `timeout`; used by the live tests. |
| construction, for each keyword in `monitored` | `.monitor(prime=False)`, then `read(timeout=1.0)` | Primes with a timed read instead of `monitor()`'s own (untimed) one, so an unresponsive service fails construction with `KTLTimeoutError` rather than hanging. `monitor()` raises `NotImplementedError` for a keyword that neither broadcasts nor can be read → `KTLUnsupportedError`. |
| construction, for the `heartbeat` keyword | the same, then `ktl.cache(service).heartbeat(keyword, heartbeat_period)` | §3.6. |

`ktl.ktlError` (and `KeyError` from `ktl.cache`) become `KTLError`; each
exception is chained to `ktl`'s original. Values cross the boundary as
plain Python values; `Keyword` objects never leave `services/base.py`. A
service holds on to the `ktl` module it was constructed with.

The service classes and what uses them. The device classes take a service
object; the GUI `Controller` and the CLI scripts construct one `NickelPoco`
and one `NSciCam` and share them.

| Class | Keywords | Methods | Notes |
| --- | --- | --- | --- |
| `services.NickelPoco` | `POCSTOP`, `POCTRCK`, `POCOT`, `POCOCMD`, `POCRAA`/`POCDECA`, `POCORAA`/`POCODECA`, `POCRAD`/`POCDECD`, `POCRAT`/`POCDECT`, `POCOBJNA`, `POCSECPA`/`POCSECPD`, `POCSECLK`, `POCGDOT`, `POCGDX`/`POCGDY`, `POCRARC`/`POCDERE`, `POCRARCT`/`POCDERET` | `movement_allowed`/`tracking`/`on_target`/`secondary_locked`/`not_moving(timeout)` (`check`); `pointing()` (`POCRAA`/`POCDECA`), `observed_pointing()` (`POCORAA`/`POCODECA`), `target()`, `object_name()`, `move_state()`, `secondary_position()`, `secondary_demand()` (`read`); `set_secondary_lock`, `set_secondary_demand`, `set_object_name` (`POCOBJNA`), `set_pointing_demand` (`write`; `POCRAD`/`POCDECD` as binary radians); `watch_move_start()` (subscribes to `POCOCMD` once; returns an event set on its next broadcast of `1`); `offset_ra(east)`/`offset_dec(north)` (`POCRARC`/`POCDERE` as binary radians), `mark_on_target()` (`POCGDOT = 1` only), `relative_offset()` (`POCRARCT`, `POCDERET` in arcsec), `guider_correction()` (`POCGDX`, `POCGDY` in arcsec; `POCGDX` an angle of RA) | Monitors `POCSTOP`, `POCTRCK`, `POCOT`, `POCSECLK`, `POCSECPA`, `POCRAA`, `POCDECA`; heartbeat `POCHEART`. Never writes `POCSTOP`. |
| `services.NSciCam` | `EXPSTATE`, `EXPOSE`, `FITSFILE`, `EXPRESULT`, `DISP0CLK`; plus its helpers' keywords | `exposure_state()`, `exposure_result()`, `fits_file()` (`read`); `exposure_state_is(state, timeout)`, `exposure_ended(timeout)` (`EXPSTATE` `Ready` or `Error`), `fits_file_changed(previous, timeout)` (`check`); `start_exposure()` (`EXPOSE = Go`) | Monitors `EXPSTATE`, `FITSFILE`, `EXPOSURE`, `AMPCONF`, `BINNING`; heartbeat `DISP0CLK`. |
| `services.nscicam.ExposurePath` (`NSciCam.path`) | `FITSFILE`, `RECORD`, `SCRATCHDIR`, `RECORDDIR`, `FITSPREFIX`, `OBSNUM`, `FITSSUFFIX` | `previous` (`FITSFILE`), `next`, `for_obsnum` | `for_obsnum` compares `RECORD` with `== 'Yes'` (case-sensitive). |
| `services.nscicam.ExposureConfig` (`NSciCam.cfg`) | `RECORD`, `EXPOSURE`, `AMPCONF`, `AMPCONFLIST`, `BINNING`, `OBJECT` | `configure` (incl. `object_name` → `OBJECT`), `exptime`, `current_settings`; `setting_value(key, ascii)` (class method) converts a broadcast value | Reads `AMPCONFLIST` at construction. `keywords` maps each setting to its keyword. |

| Where | Uses | Notes |
| --- | --- | --- |
| `focus.Focus` | `NickelPoco` | Each check goes through `require` (false → `ValueError`, no reply → `KTLTimeoutError`). `set_to` checks `movement_allowed(0.5)`, unlocks (`POCSECLK` → `off`), writes `POCSECPD`, then `secondary_locked(30)`. |
| `focus.FocusSequence.set_focus` | `NSciCam` | `exposure_state_is('Ready', 0.5)` before every focus move a sequence makes, then `Focus.set_to`. |
| `exposure.Exposure` | `NSciCam` | `expose` waits for `Ready` (15 s), configures, notes `FITSFILE`, writes `Go`, waits for `Start` (30 s), then for `Ready` or `Error` (exposure time + 90 s) -- `Error` fails, quoting `EXPRESULT` -- and finally for `FITSFILE` to change (`FILE_TIMEOUT`, 30 s). |
| `slew.NickelTelescopePointing` | `NickelPoco` | `slew_to(ra, dec)` (J2000) checks `movement_allowed`/`tracking`/`not_moving` (0.5 s each; warns if `move_state()` is `-1`); with a `name`, writes it to `POCOBJNA` (`set_object_name`) and warns if `object_name()` doesn't then match; calls `watch_move_start()`, writes the target with `set_pointing_demand` (`POCRAD`, then `POCDECD`, binary radians), and waits 2 s for `POCOCMD` to broadcast `1`; if no move starts, it returns only if `target()` is the requested one and `on_target`; then `not_moving(300)`, raises on `POCOCMD = -1` or if `target()` isn't the requested one (1″), and warns if not `on_target(10)`. Logs the target in sexagesimal. `apply_offset(east, north)` makes the same three checks, reads `relative_offset()` (logged if non-zero), then `watch_move_start()`, `offset_ra` and `offset_dec` back to back (a zero axis skipped), a `POCOCMD` broadcast of `1` within 2 s, and `not_moving` (`-1` failing); then the totals (`relative_offset()`) must equal the starting ones plus the offset, each within 1% of the larger of the axis's move and its expected total, but at least 0.05″ (a match outside 0.05″ is logged: poco's totals don't exactly reproduce large offsets, e.g. −246.73″ for −246.67″ on 2026-12-07). If they are short, it watches (`watch_move_start()`) up to 3 s for a separate second move and waits for it too; if none starts, it reads the totals once more and raises if they still don't match. 60 s in all; it doesn't mark. `mark_centered()` makes the same three checks, reads `relative_offset()` and refuses if it is zero or its size exceeds `pointing.MAX_MARK_OFFSET` (900″, 15′, room for a coarse offset from POCO; e.g. refuses long tracking-off drift); then `mark_on_target`, polls `relative_offset()` until both are within 0.01″ of zero (5 s, else raises), logs the `guider_correction()` change on the sky (`POCGDX` × cos Dec), and warns if not `on_target(30)`. The timeouts are module constants in `slew.py`, set from times measured on 2026-12-02. |
| GUI `Controller` (subscriptions) | both | Status indicators, position display and the "Mark centered" button: `subscribe`s to `POCSTOP`, `POCTRCK`, `POCOT`, `POCSECLK`, `POCSECPA`, `POCRAA`, `POCDECA`, `POCRARCT`, `POCDERET`, `EXPSTATE`; values reach the GUI thread through a queued Qt signal (`gui/ktl_bridge.py`). No polling. |
| GUI `Controller` (exposure fields) | `NSciCam` | `subscribe`s to `EXPOSURE`, `AMPCONF`, `BINNING`, so the Single/Grid/Auto fields follow the camera; a committed edit is written at once with `cfg.configure(...)`, on the GUI thread (no timeout). |

The same usage, by keyword. "Controller" means the GUI's subscriptions. Every
keyword that is checked with `waitFor` or displayed is also monitored (see
the service rows above). A
keyword used by more than one class is still a single shared `Keyword`
object (§2.1).

| Keyword | Used by | How |
| --- | --- | --- |
| `nickelpoco.POCSTOP` | `focus.Focus`, `slew.NickelTelescopePointing`, Controller | `waitFor('== allowed')` before moving the focus or slewing; subscribed to for the Slew indicator. |
| `nickelpoco.POCTRCK` | `slew.NickelTelescopePointing`, Controller | `waitFor('== on')` before slewing; subscribed to for the Track indicator. |
| `nickelpoco.POCOT` | `slew.NickelTelescopePointing`, Controller | `waitFor('== 0')` after a slew (and when a slew starts no move) and after `POCGDOT`; subscribed to for the On Target indicator. Not a gate: it reads `1` whenever a relative offset is applied. |
| `nickelpoco.POCORAA`/`POCODECA` | `tools/telescope/check_precession.py` | Read (`NickelPoco.observed_pointing()`) to compare the observed position with the apparent coordinates. |
| `nickelpoco.POCRAA`/`POCDECA` | `slew.NickelTelescopePointing`, Controller | Read (`NickelPoco.pointing()`, `NickelTelescopePointing.current`) as the position "Find nearest" searches from (GUI, `nickel_slew_to_nearest`, `check_precession`) and for the cos(Dec) of the zero-point log; subscribed to for the Slew tab's position display and the object-name check: the actual position in the targets' catalog frame. |
| `nickelpoco.POCRAD` | `slew.NickelTelescopePointing` | Written with the target RA (J2000), as binary radians (`slew_to`). |
| `nickelpoco.POCDECD` | `slew.NickelTelescopePointing` | Written with the target Dec, as binary radians, after `POCRAD` (`slew_to`); the move starts after this write. |
| `nickelpoco.POCOCMD` | `slew.NickelTelescopePointing` | `waitFor('!= 1')` before and after each move, then read; subscribed to (once per `NickelPoco`) to see the move start (`slew_to`, `apply_offset`). |
| `nickelpoco.POCRAT`/`POCDECT` | `slew.NickelTelescopePointing` | Read to confirm poco's target is the requested one (`slew_to`). |
| `nickelpoco.POCOBJNA` | `slew.NickelTelescopePointing` | Written with the target's name before the coordinates, when `slew_to` is given one (the GUI's Slew-tab Name, `nickel_slew_to_nearest`'s catalog name); read back to check. |
| `nickelpoco.POCGDOT` | `slew.NickelTelescopePointing` | Written `1` to mark the current position centered (`mark_centered`); then the totals and `POCOT` are waited for. |
| `nickelpoco.POCRARC`/`POCDERE` | `slew.NickelTelescopePointing` | Written back to back with the East (on-sky) and North offsets, as binary radians (`apply_offset`). |
| `nickelpoco.POCRARCT`/`POCDERET` | `slew.NickelTelescopePointing` | Read (binary) before the offset and after the moves, until they reach the request (`apply_offset`); before the mark (to refuse none, or more than 900″) and after `POCGDOT`, until both are zero (`mark_centered`). Subscribed to by the GUI Controller to enable "Mark centered" while they are non-zero. |
| `nickelpoco.POCGDX`/`POCGDY` | `slew.NickelTelescopePointing` | Read (binary) before and after the mark, to log the change on the sky (`mark_centered`). |
| `nickelpoco.POCSECPA` | `focus.Focus`, Controller | Read for the current focus; subscribed to for the Focus indicator's text. |
| `nickelpoco.POCSECPD` | `focus.Focus` | Read to skip a no-op move; written with the requested focus. |
| `nickelpoco.POCSECLK` | `focus.Focus`, Controller | Written `off` to unlock; `waitFor('== on')` for the move to finish; subscribed to for the Focus indicator's color. |
| `nscicam.EXPSTATE` | `focus.FocusSequence`, `exposure.Exposure`, Controller | `waitFor('== Ready')` before a focus move or exposure, `== Start`, then `== Ready or $nscicam.EXPSTATE == Error`, during one; monitored by `NSciCam`; subscribed to for the Exp indicator. |
| `nscicam.EXPOSE` | `exposure.Exposure` | Written `Go` to start an exposure; not monitored. |
| `nickelpoco.POCHEART` | `NickelPoco` | Monitored; registered as the service's heartbeat (§3.6). |
| `nscicam.DISP0CLK` | `NSciCam` | Monitored; registered as the service's heartbeat (§3.6). |
| `nscicam.RECORD` | `ExposurePath`, `ExposureConfig`, GUI `FocusWorker` | Read to choose the record vs. scratch directory; written by `configure(record=...)` (a bool as `Yes`/`No`). The GUI's exposure runs read it (`cfg.recording()`), write `Yes` before every exposure (`FocusSequence.record`), and write the original value back when the run ends. |
| `nscicam.FITSFILE` | `ExposurePath`, `exposure.Exposure` | Monitored; read before an exposure starts, then `waitFor('!= "<that path>"')` (quoted, so the path is one string token) for the new file; read for the last exposure's path (`.previous`). |
| `nscicam.EXPRESULT` | `exposure.Exposure` | Read only when an exposure ends in `Error`, for the camera's message. |
| `nscicam.OBSNUM` | `ExposurePath` | Read for the next observation number (`.next`). |
| `nscicam.RECORDDIR` | `ExposurePath` | Read to build a file path. |
| `nscicam.SCRATCHDIR` | `ExposurePath` | Read to build a file path. |
| `nscicam.FITSPREFIX` | `ExposurePath` | Read to build a file path. |
| `nscicam.FITSSUFFIX` | `ExposurePath` | Read to build a file path. |
| `nscicam.EXPOSURE` | `ExposureConfig`, Controller | Read/written as the exposure time; subscribed to for the exposure fields, and written when one is entered. |
| `nscicam.AMPCONF` | `ExposureConfig`, Controller | Read/written as the read speed; subscribed to for the exposure fields, and written when a speed is chosen. |
| `nscicam.AMPCONFLIST` | `ExposureConfig` | Read once, when `NSciCam` is constructed, for the valid read speeds. |
| `nscicam.BINNING` | `ExposureConfig`, Controller | Read/written as the binning; subscribed to for the exposure fields, and written when a binning is chosen. |
| `nscicam.OBJECT` | `ExposureConfig`, `focus.FocusSequence` | Written before every exposure a sequence (or the GUI's Single tab) takes: `'<object name>: focus=<focus>'` (`FocusSequence.exposure_object`). Not displayed. |

### 4.1 What the services' help says about these keywords

From `ktl_python/ktl_nickelpoco.txt` and `ktl_nscicam.txt` **[help]**. All
of these keywords broadcast, and every read and write listed supports
notify. "R" = readable, "W" = writable. Enumerated and boolean values are
listed as `index name`; the name is the `ascii` value and the index the
`binary` value.

| Keyword | Type | Values / format / units | Access | Notes |
| --- | --- | --- | --- | --- |
| `POCSTOP` | enum | `0 allowed`, `1 disabled` | R/W | "Stop motion." Writing any non-zero value **stops all motion**; a negative value **turns off motor power** (restored by writing 0). We only read it. |
| `POCTRCK` | bool | `0 off`, `1 on` | R/W | Tracking on/off. With tracking on, the desired RA/Dec position the telescope. |
| `POCOT` | int | `%d`: `0` on target and stable, `1` not yet reached, `-1` failed to reach target within the time limit | R | Seen at the telescope: `1` whenever a relative offset is applied (including tracking-off drift), until a mark or a new target. |
| `POCRAA`/`POCDECA` | double | as `POCRAD`/`POCDECD` | R | "The Actual Right Ascension/Declination of the telescope derived from the most recent encoder values. Includes all corrections enabled by poco"; `POCRAAS` gives it as "the actual mean Right Ascension". Checked at the telescope (2026-12-02): in the targets' catalog frame, updating as the telescope moves. |
| `POCORAA` | double | ascii hours, `%02d:%02d:%05.2f`; binary radians | R | Actual observed RA, from the latest encoder values. |
| `POCODECA` | double | ascii degrees, `%02d:%02d:%04.1f`; binary radians | R | Actual observed Dec. The format has no explicit sign field; how a negative Dec -- especially between 0° and −1° -- appears in ascii is **[C-layer]**. |
| `POCRAD` | double | ascii hours, `%02d:%02d:%05.2f`; binary radians | R/W | Desired RA, "where the user wants the telescope to go in sky coordinates"; no effect with tracking off. What `slew_to` writes. Seen at the telescope: catalog coordinates at `POCEPOCH` (2000); poco precesses them and adds `POCGDX`/`POCGDY` and refraction for `POCORAD`. Writing it alone starts a move; written just before `POCDECD`, the two give one move. |
| `POCDECD` | double | ascii degrees, `%02d:%02d:%04.1f`; binary radians | R/W | Desired Dec, likewise. |
| `POCORAD` | double | ascii hours, `%02d:%02d:%05.2f`; binary radians | R/W | Desired apparent RA ("POCHAD − sidereal time"). Listed as writable, but poco refuses every client write (`ERR_??? (-4016)`; confirmed in the C code). Never written. |
| `POCODECD` | double | ascii degrees, `%02d:%02d:%04.1f`; binary radians | R/W | Desired apparent Dec; likewise never written. |
| `POCRAC`/`POCDECC` | double | as `POCRAD`/`POCDECD` | R | Commanded position in the catalog frame: the target (`POCRAT`/`POCDECT`) plus the relative offset; after a mark, the target again. Seen at the telescope: broadcast when a command changes it (and continually with tracking off, as drift accumulates), so it doesn't follow the telescope during a slew. Not used. |
| `POCORAC`/`POCODECC` | double | as `POCORAD`/`POCODECD` | R | Commanded apparent position. Seen at the telescope: broadcast about every 0.12 s, even with tracking on (`POCRAC`/`POCDECC`, the commanded catalog position, do so only with tracking off). |
| `POCNXRA`/`POCNXDEC` | double | `%.8f`, radians | R/W | The next target's RA and Dec. Not used: writing them and then `POCTOTA` moves nothing (2026-12-02). |
| `POCNXEPO` | double | `%.8f`, years | R/W | The next target's epoch. |
| `POCNXEPT` | int | `%d`: `0` Julian (FK5), `1` Besselian (FK4) | R/W | The next target's epoch type. |
| `POCNXNME` | string | | R/W | The next target's name. |
| `POCTOTA` | int | `%d` | W | Writing any value moves the telescope to the target (`POCRAT`/`POCDECT`); only with tracking on. Seen at the telescope: it does not load the next target (`POCNX*`). Not used. |
| `POCRAT`/`POCDECT` | double | as `POCRAD`/`POCDECD` | R | The target; `POCOT` is `0` when the telescope is on it. |
| `POCOBJNA` | string | | R/W | "The name of the object poco is trying to point the telescope at"; what the observer GUI shows as the object name. Seen at the telescope (2026-12-02): `modify` sets it, spaces included (`"Focusing 00"`); writing only `POCRAD`/`POCDECD` leaves it unchanged. |
| `POCOCMD` | int | `%d`: `0` at the commanded position and stable, `1` not yet, `-1` failed | R/W | Unlike `POCOT`, `0` with a relative offset applied. Seen at the telescope: `1` → `0` for every move (slews, relative moves, tracking off and on, `POCMVFIN`), rising 0.04–0.4 s after the command. |
| `POCMVFIN` | int | `%d` | R/W | Seen at the telescope (2026-12-02): writing `1` re-acquires the current target (a move; `POCOCMD` cycles) and it reads `0` when done, `-1` when another command moves the telescope. Not used. |
| `POCGDFIN` | int | `%d`: `1` moving, `0` finished, `-1` failed | R/W | "Guider move finished." Writing any value sets it to `1`. Seen at the telescope: it returns to `0` about 1.5 s later whether or not a guider offset is written, so it can't be waited on. Not used. |
| `POCGDIX` | double | `%.8f`, radians | W | "Increase the guider's offset in X by this amount"; X is RA when the guider rotation `POCGDRO` is 0. Seen at the telescope to start a move, but not used (see `POCGDFIN`). |
| `POCGDIY` | double | `%.8f`, radians | W | Likewise for Y (Dec). |
| `POCGDOT` | int | `%d` | W | "Tell poco that the current position of the telescope matches the desired position, and the guide offsets should be set accordingly." Seen at the telescope to fold the relative offsets into `POCGDX`/`POCGDY` and zero them. |
| `POCRARC` | double | ascii hours, `%02d:%02d:%05.2f`; binary radians | W | Relative move in RA, in plate coordinates (corrected for cos(Dec)): adds to the total offset and moves the telescope (5.5–7.7 s for 5–10″, 19.9 s for 320″). No effect with tracking off. A second relative move written during the first merges into it. |
| `POCDERE` | double | ascii degrees, `%02d:%02d:%04.1f`; binary radians | W | Relative move in Dec: adds to `POCDERET`. No effect with tracking off. |
| `POCRARCT`/`POCDERET` | double | as `POCRARC`/`POCDERE` | R/W | Total relative offset in RA (plate coordinates) and Dec; reset by a new target or a mark. With tracking off, poco adds the sky's drift to them; it stays after tracking resumes. (`POCRARET`, the RA total in true RA, is what a mark folds into `POCGDX`.) |
| `POCGDX`/`POCGDY` | double | `%.8f`, radians | R | The guider correction: the pointing zero point, which persists from target to target. A mark adds `POCRARET` (true RA, so `POCGDX` changes by e / cos(Dec) for e arcsec East) and `POCDERET`. |
| `POCSECPA` | double | `%.8f`, "made-up units" | R | Actual secondary-mirror position. |
| `POCSECPD` | double | `%.8f`, "made-up units" | R/W | Desired secondary-mirror position. |
| `POCSECLK` | bool | `0 off`, `1 on` | R/W | Secondary-mirror lock. |
| `EXPSTATE` | enum | `0 Ready`, `1 Error`, `2 Start`, `3 Exposing`, `4 Readout`, `5 Paused`, `6 Aborting`, `7 Unknown` | R | Derived from the acquisition phase: `Ready` = done, `Start` = starting (likely brief), then `Exposing`, then `Readout`. |
| `EXPOSE` | enum | `0 None`, `1 Abort`, `2 Stop`, `3 Start`, `4 StartX`, `5 Go` | R/W | `Go` is a "smart start": `StartX` or `Start` depending on the trigger mode. `Abort` discards the current exposure. |
| `RECORD` | bool | `0 No`, `1 Yes` | R/W | Whether files are recorded (vs. scratch). |
| `EXPRESULT` | string | | R | On success, "the FITS filename" (whether a full path isn't stated); **on error, the filename followed by a message** from the camera library. |
| `OBSNUM` | int | | R/W | Auto-incremented after each exposure. Separate values are kept for Guider and NonGuider modes. |
| `RECORDDIR`, `SCRATCHDIR` | string | | R/W | Directories for recorded/scratch files. |
| `FITSPREFIX`, `FITSSUFFIX` | string | | R/W | Filename prefix/suffix. Separate `FITSPREFIX` values are kept for `RECORD` = No/Yes. |
| `EXPOSURE` | double | `%.3f` s, range 0 .. ∞ | R/W | The camera may increase the requested time slightly to a valid value. |
| `OBJECT` | string | | R/W | "Object name", recorded with the exposure. |
| `AMPCONF` | string | | R/W | Amplifier and read speed; valid values come from `AMPCONFLIST`. Our `Fast`/`Slow` aliases (`1.0MHz`/`0.05MHz`) are both valid, and match the choices the data-acquisition GUI offers observers. |
| `AMPCONFLIST` | string | comma-separated | R | Valid `AMPCONF` values. Not in the help; at the telescope (`gshow`, 2026-11-17): `5.0MHz,3.0MHz,1.0MHz,0.05MHz`. |
| `BINNING` | enum | `0 1,1`, `1 2,2`, `2 4,4` | R/W | Matches `ExposureConfig.expbin_options` and the GUI's binning options. |

`nscicam.FITSFILE` (string, R) -- "Full path of latest FITS file", set only
**after** the exposure completes *and* the dispatcher has finished
supplementing the FITS header; the help says it is "the keyword that other
applications should track and use". We use it for each exposure's path (§4).
`nscicam.FILENAME`, by contrast, is set when the exposure begins; we don't
use it.

## 5. Version history

| Version | Date | Summary |
| --- | --- | --- |
| `a33f3dd` | 2026-11-17 | Initial reference, from KTL Python 5.2 (`ktl_python/`) and the `nickelpoco`/`nscicam` keyword help; dictionary-style access documented and excluded from our use. |
| `b247c45` | 2026-11-17 | Moved the former §5 ("Implications and open questions") into `claude/ktl_interface_refactor.md`; this document now covers only current use and reference material. |
| `4a21d56` | 2026-11-17 | §1, §3.1, §3.2, §4 updated for the `services/` layer: the only `ktl` import (now catching any `ImportError`), 1 s read timeouts, timed priming reads, and the per-class usage tables. |
| `6227274` | 2026-11-17 | §3.4, §3.6, §4: keywords monitored at construction, heartbeats (`POCHEART`, `DISP0CLK`, provisional 30 s), `check`/`require`/`heartbeat_alive`. |
| `a37e42c` | 2026-11-17 | §3.1, §3.3, §4: callbacks (clones, delivery after reads), `KTLService.subscribe`, and the GUI's subscriptions replacing its 1 Hz poll; §3.6: heartbeat state and `isAlive()`. |
| `50b703f` | 2026-11-17 | §4: the exposure fields' subscriptions and writes; `ExposureConfig.setting_value`/`keywords`. |
| `7efcccd` | 2026-11-17 | §3.2, §4: the slew target is written as binary radians; §4.1: `AMPCONFLIST`'s values confirmed at the telescope. |
| `1ac2ce3` | 2026-11-17 | §3.4: expression syntax (quoting, `$service.KEYWORD`, `or`); §4, §4.1: exposures use `FITSFILE` for their path and fail on `EXPSTATE == Error`. |
| `8691767` | 2026-11-17 | §3.7: KTL's log routed into `nickel_focus.log`, its level following `--verbosity`. |
| `79166ad` | 2026-11-17 | §4, §4.1: `OBJECT` written before each exposure (object name and focus). |
| `8dfb0f9` | 2026-11-18 | §4, §4.1: pointing offsets through the guider keywords (`POCGDFIN`, `POCGDIX`/`POCGDIY`, `POCGDOT`). |
| `dbbe41b` | 2026-11-18 | §4: the GUI records every exposure it takes (`RECORD = Yes` before each), restoring the original setting afterward. |
| `d06f62f` | 2026-11-24 | §3.2, §4, §4.1: `slew_to` writes `POCRAD`/`POCDECD` (poco refuses client writes to `POCORAD`/`POCODECD`); `slew_to_refactor_a` (`POCRAD`/`POCDECD`) and `slew_to_refactor_b` (`POCNX*`, `POCTOTA`), sharing `POCOCMD` completion and a `POCRAT`/`POCDECT` check. |
| `662fea2` | 2026-12-02 | §4, §4.1: `apply_offset_refactor` and its keywords (`POCRARC`/`POCDERE`, `POCRARCT`/`POCDERET`, `POCGDX`/`POCGDY`). |
| `2e72511` | 2026-12-02 | §4: `ktl`'s `NotImplementedError` for an unsupported read, write or monitor (e.g. reading write-only `POCRARC`, seen at the telescope) → `KTLUnsupportedError`, so the check scripts' tolerant recorder skips write-only keywords. |
| `5842e5a` | 2026-12-02 | §4, §4.1, from the 2026-12-02 tests: `slew_to` and `apply_offset` are the final algorithms (POCRAD/POCDECD with POCOCMD completion; relative moves written back to back, then the mark, refusing more than 300″ already applied). Removed the next-target and guider-offset paths (`POCNX*`, `POCTOTA`, `POCGDFIN`, `POCGDIX`/`POCGDIY`) from §4; §4.1 records what was seen of them, of `POCOT`, `POCOCMD`, `POCRARCT` (tracking-off drift) and `POCGDX` (true-RA units).
| `45b952f` | 2026-12-02 | §4: `apply_offset` no longer marks; the new `mark_centered` does (refusing no offset or more than 300″), and the GUI subscribes to `POCRARCT`/`POCDERET` for its "Mark centered" button. |
| `3f6d008` | 2026-12-02 | §4: `OFFSET_TIMEOUT` 30 → 60 s (a 320″ relative move took 19.9 s in the Part 3 dry run). |
| `85e5ea2` | 2026-12-02 | §4, §4.1: `slew_to(ra, dec, name)` writes the name to `POCOBJNA`; `NickelPoco.set_object_name`/`object_name`. |
| `9cb2ed3` | 2026-12-02 | §4, §4.1: `NickelPoco.pointing()` reads `POCRAA`/`POCDECA` (actual, catalog frame) instead of `POCORAA`/`POCODECA`, now `observed_pointing()`; the GUI's position display, object-name check and "Find nearest" use it. |
| `f649f8e` | 2026-12-07 | §4: `apply_offset`'s totals check allows 1% of the move or expected total (at least 0.05″), after a −246.67″ offset read back −246.73″; once the move has stopped short, it waits only 3 s (`OFFSET_SETTLE`) for a separate second move, not the rest of `OFFSET_TIMEOUT`. |
| (uncommitted) | 2026-12-08 | §4: `mark_centered` refuses totals over `pointing.MAX_MARK_OFFSET` (900″, 15′) instead of `MAX_POINTING_OFFSET` (300″), which a coarse offset from POCO for a star outside the field plus the fine offsets can exceed (360″ on 2026-12-07). |
