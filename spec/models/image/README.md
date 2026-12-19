# The image build's model

`image.smt2` models REQUIREMENTS.md's Installation and running › Image build (SPEC-27): how the
sandbox's run checks and, where needed, builds a session's image, and when it removes old images.

The diagram shows one session's run, whichever driver started it. Each transition is labelled with
its condition and the requirements whose clauses give it. A build by hand (INST-37) is not shown: it
always runs `docker build`, with no lock, tag move or removal.

```mermaid
stateDiagram-v2
    state "Waiting for the other session (says so)" as Waiting
    state "Checking the image under the lock" as Checking
    state "Image up to date, no docker build" as UpToDate
    state "Building on the newest base images" as Building
    state "Tag moved to the new image" as Built
    state "Build failed, tag left on the old image" as Failed
    state "Removing old images" as RemoveAtStart
    state "Container running" as Running
    state "Removing old images" as RemoveAtEnd
    state "Removal left to the session holding the lock" as Deferred

    [*] --> Waiting : another session checks, builds or removes (INST-32)
    [*] --> Checking : no other session holds the lock, the tag the project's, or the group's for a project group's run on no project (INST-33)
    Waiting --> Checking : the other session is done (INST-32)
    Checking --> UpToDate : built from the session's build inputs (INST-35, INST-134)
    Checking --> Building : inputs changed or no image has the tag (INST-31, INST-133)
    Building --> Built : build succeeded (INST-34, INST-38, INST-47)
    Building --> Failed : build failed, or BUILD_TOOLS names no recipe (INST-130, INST-131)
    UpToDate --> RemoveAtStart : on the earlier base images (INST-36, INST-46)
    Built --> RemoveAtStart : old image removed unless a container uses it (INST-46)
    Failed --> RemoveAtStart : whether or not the build succeeded (INST-46)
    RemoveAtStart --> Running : image up to date or built (INST-31, INST-35)
    RemoveAtStart --> [*] : build failed, no container, exit with the build's status (INST-130)
    Running --> RemoveAtEnd : container ends, lock free (INST-137)
    Running --> Deferred : container ends, another session holds the lock (INST-137)
    RemoveAtEnd --> [*]
    Deferred --> [*] : that session removes them before it lets go (INST-46)
```
