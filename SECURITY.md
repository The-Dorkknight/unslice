<!-- Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight) -->
<!-- Licensed under the PolyForm Noncommercial License 1.0.0. No warranty. -->

# Security

Please report security problems privately through GitHub: the repository's **Security** tab → *Report a vulnerability*.

What to know: Unslice is Python code that runs with your rights inside Twoo STEP CAD Toolbox, like any plug-in;
there is no sandbox. It only reads the file you give it and writes its two results. It opens zip archives
(`.3mf`, `.ufp`) read-only and in memory, never extracting them to disk, and never downloads anything. A crafted
file can at worst make it slow or fail; the STEP is built in a separate process with a stall limit.
