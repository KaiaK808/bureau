section: Fixed

- File-overlap admission no longer stops a ticket with 18 when another lane pushes a branch at the moment admission snapshots it. The branch and base snapshot fetches now write only their private refs and leave remote-tracking refs alone, so a concurrent push can no longer hold the ref lock they need. Missing branches and other fetch failures keep their stop codes and messages. No upgrade step is needed.
