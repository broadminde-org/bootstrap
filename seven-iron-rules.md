https://www.youtube.com/watch?v=J9Mto-SW6VA

Plan changes and pay attention to blast radius!
Low blast radius can use cheaper models


# Code is context

avoid 'prose engineering'

Prose is a depreciating liability
I have been plagued by this


We have many rules in our AGENTS.md - ALWAYS do this, NEVER do that, etc

none of them are deterministic

Match them to deterministic tools



for instance

'ALWAYS use camelCase for variables' => this can be done by a linter

"Never use 'any' type" -> can be handled by a type system

"Always run tests before committing" -> can be done by a hook

etc




Avoid comments for everything. LLMs are really bad about this. it just builds and builds

instead - write code in a way that its understandable without comments
use long descriptive function and variables names

Type System
Explicit Function Names
Linters
Static Code Analysis




Single Record principle

There should be only ONE place where we specify how to do something, preferably as a deterministic rule

Example - "Format dates as ISO 8601"

instead of putting this as a rule in AGENTS.md, and other places, just define it as code:

const formatDate = (d) => d.toISOString()



# Code is cheap, show me the tests

A test is an executable SPEC

The Testing Pyramid

lots of end to end to end
some integration
only a bit of Unit ? do it for important things


writing test suites is expensive and end to end tests are generally the most valuable at the end of the day. 


# Estimate the blast radius

Should you read the code?

its not a question of if, its a question of WHEN.

if the change will affect a lot of things then yes
if it won't, (for instance a small UI appearance adjustment) then no


Your product
YOur Users
Your architecture


# HAND OFF EARLY AND OFTEN

I am bad about this. and omnigent can probably help immensely

WORK IN SHORT, FOCUSED SESSIONS, WITH CLEAR INPUTS AND SPECIFIC GOALS
Every models token window has a smart zone at the beginning and dumb at the end
MattPocock starts getting worried about 150k tokens. turn it into a spec. /to-spec /to-tickets - a ticket is for a session



Prompt ->
Planning session -> Specs -> 
Implementation SEssion -> diff -> 
Verification Session (push failing tests back to implementation session) -> approval -> commit session


Task Model-Effort Matrix
use appropriatly sized models 


# BEWARE OF ARCHITECTURE DRIFT

I think i'm not too bad with this already - i have a tendency to get a bunch of architecture options, compare them to each other a lot, and then pick the best one for the job. 

AIs tend to overengineer - beware of this! corvid is probably full of this lol


# Verify Beyond Testing

"Given enough eyeballs, all bugs are shallow"

## Static Analysis 
Reads the code
 
 - Type Checker
 - Linter
 - Cylcomatic Complexity 
 - Code Duplication
 - Dead Code
 - Dependency Scan


Cyclomatic Complexity
https://en.wikipedia.org/wiki/Cyclomatic_complexity
quantatative measure of how many different paths exist through the programs code. Uses a control flow graph.

Dependency Scan 
Package dependencies, to find vulnerabilities


## Dynamic Analysis
Runs the code

 - End to End Tests
 - Integration Tests
 - Unit Tests
 - Load Tests
 - Lighthouse Audit

## Agentic Verification
Agent Uses the App

 - Agentic Code Review (can be annoying, can find bugs that don't really matter / aren't actually bugs)
 - Agent Browser Testing (Good for anything you can't really do an end to end test for)

 - Formal Verification: check 'theorems' with an infinity of inputs. this is more of a research topic rn


## Always Back-Propogate
Look at your coding session - anything to change in your system to improve everything?
I do this with kilo-session-reports 

Every mistake, broken test, production bug, is an invitation to iterate on your verification layers






# MATT POCOCK
https://www.youtube.com/watch?v=mU8WKII1gpk



## Tactical coding vs Strategic coding

### Tactical
AI is great at this, it loves to do this
(needs LESS context? )
short term goals


### Strategic
AI is terrible at this
(Use human planning, utilize many deterministic verifications)
Long term goals


Vibe Coding = Coding without thinking about the code
Its only a starting point
tactical coding will take everything down



# Ontology

Read again about Ontology and start doing it for documentation of systems and organizations

Start with your personal finances
