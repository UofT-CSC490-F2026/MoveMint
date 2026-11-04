# Intro
- Reference a3.pdf (in this directory) for project specifications
- We are using Modal for GPUs

# Code Structure
- Want ONE clean copy of nanochat, abalations and edits are based on architecture (git?)patches to a temporary copy on Modal.
- A single command entry point (script) which specifies which patch to use (or none at all, i.e. "baseline"), and whether its running locally OR on modal
- Entry point should be in the root of /a3, all patches should be located in /experiments
- Create an output for runs, timestamp it, and specify the patch in the filename
