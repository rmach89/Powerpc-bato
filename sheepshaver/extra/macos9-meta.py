#!/usr/bin/env python3
"""Game-list details for the "Mac OS 9" entry of Power Macintosh. Fills only
fields that are empty, so your own edits (and art you set) are kept."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mobygames as m  # noqa: E402

FIELDS = (
    ("name", "Mac OS 9 Desktop"),
    # ES sorts by sortname when there is one: "!" comes before any letter or
    # number, so the desktop stays at the top of Power Macintosh
    ("sortname", "!Mac OS 9 Desktop"),
    ("desc", "Apple's last classic Mac operating system, released in October 1999. "
             "Mac OS 9 introduced Sherlock 2 for searching your Mac and the web, Multiple "
             "Users, Keychain password storage, AppleScript over TCP/IP and software updates "
             "over the internet. This Power Macintosh runs version 9.0.4, the last release "
             "SheepShaver supports. Picking it starts the Mac OS desktop: install and run "
             "programs, move files through the Unix disk, then choose Special > Shut Down to "
             "return to EmulationStation."),
    ("developer", "Apple Computer"),
    ("publisher", "Apple Computer"),
    ("releasedate", "19991023T000000"),
    ("genre", "Operating System"),
    ("players", "1"),
    ("lang", "en"),
)


def main():
    force = "--force" in sys.argv
    tree = m.load_gamelist()
    game = m.entry_for(tree, "Mac OS 9.sheep")
    # the name earlier versions gave it is updated too
    if (game.findtext("name") or "").strip() == "Mac OS 9":
        game.find("name").text = "Mac OS 9 Desktop"
    for tag, value in FIELDS:
        m.set_field(game, tag, value, force)
    m.save_gamelist(tree)


if __name__ == "__main__":
    main()
