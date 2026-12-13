# Instrumented loopback routing and markers

`MarkerProxy` forwards real HTTP requests to services that the operator explicitly
configures. It signs observations of route selection, upstream responses, and
errors. It also supplies a fresh trace ID and an expiring routing marker to both
the selected backend and the requesting client.

The initial release binds only to loopback and accepts only HTTP loopback
backends. A routing marker authenticates a routing claim under the configured
shared key. It is not an authorization credential, a measurement of a running
binary, or evidence that the client is an AI agent.

## The trust boundary

The boundary owns these response and upstream request headers:

| Header | Meaning |
| --- | --- |
| `X-AIOC-Trace` | A new random trace ID generated for this connection's request. |
| `X-AIOC-Marker` | The proxy's signed claim linking that trace to its selected backend and configured cohort. |

Incoming copies are discarded. The proxy also discards all incoming `X-AIOC-*`
headers, including actor labels, and propagation headers such as `traceparent`,
`tracestate`, `baggage`, `X-B3-*`, `X-Request-ID`, and `X-Correlation-ID`. Forwarded
address claims are removed as well. A backend cannot replace the marker or trace
in the response: upstream copies are removed and the proxy supplies its own.

Client actor labels do not establish identity. The proxy's actor is
`unattributed-client`, both in the marker and in its events. It may record the
boolean `client_actor_claimed` to show that an actor header was present, but it
does not retain that header's contents.

For a known AI workflow, instrument the producer separately using its own
configured producer identity and key. After the request completes, the producer
can sign its action event with the returned `X-AIOC-Trace`. This makes a shared
trace available for correlation. The producer's configured attestation supplies
the AI provenance; a trace match, marker, HTTP header, or model opinion does not
upgrade an unattributed client into a verified AI actor. Trace correlation also
does not independently prove every claimed causal relationship.

An event's `attributes.marker.verified` field is trustworthy only when the entire
event has a valid attestation from a configured observer producer. The relational
analyzer performs that check. Imported JSON claiming `verified: true` cannot
establish this trust on its own.

## Python interface

```python
from ai_observatory.markers import MarkerCodec
from ai_observatory.proxy import MarkerProxy

codec = MarkerCodec(observer_key, issuer="load-balancer", ttl_seconds=300)
token = codec.issue("trace-123", "unattributed-client", "backend-123")
verification = codec.verify(token, trace_id="trace-123")

proxy = MarkerProxy(
    ["http://127.0.0.1:8001", "http://127.0.0.1:8002"],
    observer_key,
    store.append,
    host="127.0.0.1",
    port=0,
    policy="round_robin",
    timeout=10,
    max_body_bytes=1048576,
    max_inflight=32,
    producer_id="load-balancer",
    cohort="baseline",
)
info = proxy.start()
print(info["url"])
# The operator or an instrumented client makes requests to info["url"].
# Keep the process running for the required observation period.
# When the observation period ends:
proxy.stop()
```

`observer_key` is a private `bytes` value containing at least 32 cryptographically
random bytes. `store` is an open `Store` with a separately managed storage key.
Keep both keys in the operator's private configuration across restarts; sample
keys in tests are only test fixtures. The deployment and CLI documentation
describe the product's persistent configuration and service lifetime.

`event_sink` is a bounded, thread-safe callable, such as `Store.append`. The proxy
calls it synchronously with a signed, normalized event. If the route observation
cannot be recorded, the proxy returns `503` before forwarding. If recording fails
after a request has reached the backend, it increments `event_sink_errors`; it
does not replay the request. A custom sink must return promptly and must not call
`stop()` from inside a handler. The supplied persistent store is the intended
production sink.

`start()` is idempotent while running. It returns `host`, `port`, `url`, `policy`,
`cohort`, `producer_id`, `max_inflight`, and a `backends` list containing public
backend IDs and configured URLs. `address` is a `(host, port)` pair. `stop()` is
idempotent and closes listeners and active client/upstream sockets, then joins
worker threads. The class also supports a `with MarkerProxy(...) as proxy:`
context manager. A stopped instance can be started again; an ephemeral port can
change on restart.

The `trusted_producers` constructor argument is accepted for the common product
interface, but does not let the proxy trust inbound claims. Configure trust on
the event reader/analyzer. For the default proxy identity, the trust entry is:

```python
trusted_producers = {
    "load-balancer": {
        "key_hex": observer_key.hex(),
        "actor_kind": "observer",
        "component_id": "load-balancer",
    },
}
```

A custom `producer_id` changes the event attestation producer and marker issuer.
The component remains `load-balancer`. Configure the matching producer entry.
Keep the observer key distinct from any key used by an AI actor.

## Marker format and verification

The token has three dot-separated sections: `v1`, canonical JSON encoded as
unpadded base64url, and a base64url HMAC-SHA256 digest. The HMAC binds the version
and encoded payload under a marker-specific domain separator, separate from the
event-attestation format.

| Payload key | Verified result field | Value |
| --- | --- | --- |
| `v` | `version` | Integer `1`. |
| `iss` | `issuer` | Configured issuer identity. |
| `tid` | `trace_id` | Proxy-generated trace identity. |
| `aid` | `actor_id` | The boundary's actor classification, currently `unattributed-client`. |
| `bid` | `backend_id` | Identity of the backend selected for this request. |
| `coh` | `cohort` | Configured safe cohort label. |
| `iat` | `issued_at` | Integer Unix issuance time. |
| `exp` | `expires_at` | Integer Unix expiry time. |

The token is readable, so identifiers must not contain secrets. Identifiers are
restricted to 1–128 ASCII characters: an alphanumeric first character followed
by alphanumerics or `_ . : @ / -`. There is no arbitrary metadata field. Tokens
are capped at 4096 characters and their decoded JSON payload at 2048 bytes.

Verification authenticates the signature, exact schema, version, canonical
encoding, configured issuer, safe identifiers, issuance time, and expiry. It
rejects duplicate claims, noncanonical encodings, unknown fields, future issuance,
and expired tokens. At the exact expiry second the token is expired. Issued TTLs
may be 1–86400 seconds; the default is 300. If an expected `trace_id` is supplied,
it must match exactly. The machine clock is part of this trust assumption.

Successful verification returns `verified: true`, `reason: "ok"`, and the fields
shown above. Failure returns only `verified: false` and a bounded reason such as
`invalid_signature`, `expired`, `issuer_mismatch`, or `trace_mismatch`. Untrusted
claims are never copied into a failed verification result. A marker issued with
one configured key does not verify under another key.

The proxy logs the verified claims at observation time, not the marker token.
Later expiry does not invalidate the historical event's signature. Readers
must still verify that event under an appropriate observer key. Shared-key HMAC
cannot supply independent non-repudiation: any party possessing the same key can
produce a valid marker or attestation in that key's domain.

## Backend configuration and routing

Configure 1–32 backend URLs. Supported destinations are numeric loopback
addresses, such as `127.0.0.1` and `[::1]`, or the exact hostname `localhost`,
which is canonicalized to `127.0.0.1` without DNS resolution. Non-loopback hosts,
other domain names, credentials, query strings, fragments, and non-HTTP schemes
are refused. Duplicate canonical URLs are refused. URL paths can provide a fixed
prefix: `http://127.0.0.1:8001/v1` plus `/chat/completions` forwards to
`/v1/chat/completions`.

A backend ID is a stable truncated SHA-256 digest of its canonical configured
URL. This identifies a configured destination; it does not prove which program,
container image, or model is running there. Use the component inventory and
separate provenance where those distinctions matter.

Two routing policies are supported:

- `round_robin` selects successive backends in configuration order under a lock.
- `trace_hash` deterministically maps the newly generated trace and configured
  cohort to one backend. The client cannot provide the trace used for selection.

The cohort is a configuration label, never an inbound request instruction. Both
policies choose only among the explicitly configured backends. They send no
health probes, discover no new targets, inject no delays, modify no application
bodies, and do not generate additional application traffic. A backend failure is
recorded against the selected backend; it does not trigger a retry or failover.

## HTTP behavior and bounds

The proxy accepts HTTP/1.0 and HTTP/1.1 origin-form requests. It supports `GET`,
`HEAD`, `POST`, `PUT`, `PATCH`, `DELETE`, and `OPTIONS`; `CONNECT`, `TRACE`,
absolute URL targets, and protocol upgrades are unsupported. Each connection
serves one request and closes. It has no WebSocket, HTTP/2, or transparent SSE
streaming mode. Responses are buffered within the configured body limit before
delivery, which is suitable for bounded JSON APIs and non-streaming
OpenAI-compatible requests.

| Bound | Default and permitted configuration |
| --- | --- |
| Concurrent admitted connections | 32; configurable from 1 to 128. |
| Listener backlog | Twice the admitted limit, with a minimum of 8 and maximum of 128. |
| Body size | 1 MiB for each request and response; configurable from 1 byte to 16 MiB. |
| Header bytes | 32 KiB total and 8 KiB per header line. |
| Request target | 8 KiB. |
| Phase timeout | 10 seconds; configurable from 0.05 to 60 seconds. |

The timeout bounds header acquisition, request-body acquisition, and the complete
upstream operation separately. A slow sequence of upstream bytes cannot extend
the upstream phase indefinitely. These phase bounds are not a single end-to-end
latency guarantee: a request can consume several phases, plus bounded store
work. Memory scales with the admitted limit and the body cap, so size them for
the host and expected workload. Overload receives `503` without creating another
request worker. Header acquisition that exceeds its deadline closes the
connection and records a timeout observation.

Request `Transfer-Encoding` and `Expect` are rejected in this release. Duplicate
or invalid `Content-Length` is rejected. Response chunked encoding is decoded
within the response cap; ambiguous response framing and incomplete advertised
bodies are rejected. `HEAD` preserves the upstream resource length without
sending a body. The proxy rebuilds `Host`, framing, marker, trace, and connection
headers, and strips hop-by-hop headers plus headers nominated by `Connection`
on both sides.

Ordinary application headers, including backend authentication headers and
cookies, can be forwarded. Their values are excluded from events. Redirects are
returned to the caller without being followed. Direct numeric socket connections
ignore ambient HTTP proxy environment variables. No upstream operation is
automatically retried, including a POST that disconnects after the backend may
already have applied its effect. The calling application remains responsible for
its own idempotency and retry policy.

Common outcomes are `400` for invalid framing or targets, `405` for unsupported
methods, `408` for a request-body deadline, `413` for an oversized request body,
`417` for an expectation, and `431` for oversized headers. Backend connection,
protocol, framing, and response-size failures return `502`; an upstream deadline
returns `504`. Concurrency refusal, a failed initial observation write, or an
operator stop returns `503` when a response can still be sent. Error bodies use
stable categories and never include exception text or backend payloads.

## Observations and operational visibility

The proxy signs normalized events with `source: "proxy"`,
`component_id: "load-balancer"`, `actor_id: "unattributed-client"`, a generated
trace ID, and the configured observer producer:

| Event | Observation |
| --- | --- |
| `http.route` | A selected backend before dispatch, with method, policy, cohort, byte count, and verified marker claims. |
| `http.response` | An upstream HTTP response received within bounds, with status, body byte count, and elapsed time. |
| `http.error` | A rejected request, failed forwarding attempt, client delivery failure, or admission/header timeout. |

Response and forwarding-error events link to the route event using `parent_id`.
An upstream response is recorded as `received`; this does not assert that the
client consumed the entire response. A detected client-delivery failure produces
an additional error observation. Rejected requests without a selected route have
no backend marker. An overload refusal can be observed before any HTTP request
metadata has been read.

Events contain no raw body, raw request target, query value, authorization value,
cookie, marker token, or client actor-label contents. A SHA-256 digest of the
request target and a query-present boolean permit limited comparisons without
retaining its plaintext. A digest is not encryption: low-entropy values can
still be guessed, so treat operational metadata as private data.

`stats()` reports request/response/error/rejection counts, active and overloaded
connections, body byte counts, per-backend route selections, sink errors, and
unhandled-handler error counts. Route-selection counts include selection before
a sink refusal. The counters describe this process lifetime and are not a
replacement for persistent event evidence. A failed sink may leave an observation
gap; the counter keeps that limitation visible. Default HTTP access logging is
disabled to avoid retaining URLs, headers, or unsafe exception details in a
second log channel.

## Verification

Run the real local HTTP acceptance tests with:

```bash
python -m unittest discover -s tests -p test_proxy.py -v
```

The tests create their own ephemeral loopback backends. They exercise marker
tampering and expiry, claim/schema checks, actual round-robin routing, trace-hash
consistency, client/backend header spoofing, signed observer events, secret
exclusion, path prefixes, ignored ambient proxies, no redirect following,
non-retry of ambiguous POST effects, deadlines, request/response bounds,
unsupported framing, concurrency admission, sink failures before dispatch, and
clean shutdown during an unfinished upstream body. They do not contact external
targets or supply evidence of generic AI-detection accuracy.
