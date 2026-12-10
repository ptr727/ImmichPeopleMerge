# ImmichPeopleMerge

Find and merge similar people in Immich using face-embedding distance.

## Release History

- Version 0.1:
  - First release.
  - Finds every person and loose face within a chosen distance of one person, using Immich's face embeddings.
  - Lets you check the candidates visually and merge them into the person in bulk, with dry run on by default.
  - Keeps a journal of every merge run.
  - Explains Immich's face recognition settings, and changes them only through an opt-in admin key.
  - Tested against Immich 3.4.2 and a 4.0.0 release candidate.
