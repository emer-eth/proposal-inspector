# Proposal Inspector

**Know what changes before you vote.** Proposal Inspector puts the evidence behind a governance decision next to the decision itself. A proposal can give one person access while leaving another blocked.

[Open the web app](https://emer-proposal-inspector.vercel.app) · [Try the Onyx testnet realm](https://onyx.testnets.gno.land/r/g1jm0vrtleqdwfhawfhywpx45sj7sspnytxsjxm9/proposal_inspector) · [Watch the 52-second demo](demo/proposal-inspector.mp4)

## Try it

1. Paste the [GovDAO Proposal 21 link](https://gno.land/r/gov/dao:21) into the web app.
2. Open **Check this against an admission plan**. Try the example that is covered and the example that is missed. Compare the current submission gate with the proposed replacement.
3. On Onyx, try [the covered case](https://onyx.testnets.gno.land/r/g1jm0vrtleqdwfhawfhywpx45sj7sspnytxsjxm9/proposal_inspector:covered) and [the missed case](https://onyx.testnets.gno.land/r/g1jm0vrtleqdwfhawfhywpx45sj7sspnytxsjxm9/proposal_inspector:missed). These are recorded examples, not a claim that the mainnet proposal executed.

The Gno.land check distinguishes membership, submission access, and voting rights. The broader inspector labels recorded on-chain actions separately from off-chain votes. Payout Review includes an Arbitrum replay that distinguishes a legitimate installment from an already-paid one.

## Run locally

Requires Python 3.12+ for the web app. Run:

```sh
python3 serve.py
```

Open http://127.0.0.1:8768. Live evidence requires access to public network endpoints. The optional validator arithmetic check requires Gno v1.9.0 in your PATH and GNOROOT set to its matching source checkout. Hosted validator checking also requires its pinned platform-specific runtime; those binaries are intentionally excluded from this source repository. When evidence or the runtime is unavailable, the app withholds the numeric result.

The reusable Gno realm is in `realm/`. With Gno v1.9.0 installed, run `(cd realm && gno test .)`.

## Scope

The web app is available on Vercel and the example realm is deployed on Gno Onyx testnet. Optional Adena connection is available on the web homepage; signing and voting are not implemented. Inspection does not require a wallet. “Would change” is a projection from the observed state, not an execution receipt.
