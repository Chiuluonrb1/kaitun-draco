# Termux endpoint — implementation pending

The Termux-side connector will be supplied only after the GitHub-side bridge contract is reviewed.

Its responsibilities will be:
1. authenticate to GitHub using a narrowly scoped credential stored locally in Termux;
2. fetch only approved bridge paths and branches;
3. validate the protocol and path allowlist;
4. test proposals in a staging directory;
5. publish sanitized test reports;
6. never upload local secrets or automatically replace the live Kaitun Draco script.

The credential must never be pasted into chat or committed to this public repository.
