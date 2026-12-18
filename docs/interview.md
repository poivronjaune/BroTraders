# Requirements interview log

All times are America/Toronto (EST, UTC-05:00). "Asked" times are approximate: they are
the time of the message that prompted the question. Answers are quoted as typed.

## Q1. What is the starting point?

- Asked: 2026-12-04 21:21
- Answered: 2026-12-04 21:28
- Options: A) clean rebuild, salvaging proven parts (recommended); B) refactor BroTraders;
  C) completely fresh; D) something else.

> I am hesitant between A and B. I would prefer B full refactor. Let's do a fresh start based
> on this session. We can review later if necessary and grab stuff from the current Brotraders
> code but only if hit some snags.

Recorded as: fresh start; borrow old code only if a snag is hit.

## Q2. How much should the platform do on its own? Will you be at your computer?

- Asked: 2026-12-04 21:29 (repeated while GitHub access was being set up)
- Answered: 2026-12-04 21:47
- Options: A) signals only; B) semi-automated; C) fully automated; D) selectable per strategy.
  Recommended: design for D, build B first.

> Semi-automated since there are restrictions in Canada for fully automated trading. But I like
> the idea of designing for D so design for D but when coding and running the app, the default
> session will be B Semi-Automated. Most of the time I will be at the session, but as teh app
> gets more stable It will become unattended (we may need to add alerting throught our phone or
> other method so I can get back to the session when required)

Follow-up from Claude: IBKR's published notice restricts API orders by Canadian residents on
Canadian marketplaces, whatever the level of automation. Suggested blocking such orders.
https://www.interactivebrokers.com/docs/web-api/v1/requirements-limitations/canadian-residents-restricted-from-programmatically-trading-canadian-products

## Q3. What do you want to trade? Any price range or liquidity preference?

- Asked: 2026-12-04 21:47
- Answered: 2026-12-04 21:50
- Options: A) US stocks and ETFs (recommended); B) US plus Canadian signals only;
  C) US stocks plus options; D) futures, forex or crypto.

> Suggestion on blocking orders on Canadian marketplaces is accepted, but make sure we can
> override (for non canadian residents for example).
> Question 3: Mainly stocks and ETFs, but on multiple exchanges so we can trade overnight on
> different time zones.

Still open: price range and liquidity preference.

## Q4. Which markets do you want to trade, and in what order?

- Asked: 2026-12-04 21:50
- Answered: 2026-12-04 21:55
- Options: A) US only, including extended and overnight hours (recommended for version 1);
  B) US then Europe; C) US, Europe, then Asia-Pacific; D) all from the start.
  Suggested: design for C, build A first.

> design for C but build A first.
> I will mostly be developping this during non trading days and timeslots, make sure to keep this
> in mind in the design and for eventual simulations so we are not blocked by unavailability of
> an exchange.

Still open: which European and Asia-Pacific exchanges come later.

## Q5. How should the platform connect to IBKR?

- Asked: 2026-12-04 21:55
- Answered: 2026-12-04 21:59
- Options: A) TWS API through TWS; B) TWS API through IB Gateway; C) both, selected by
  configuration (recommended, with ib_async and paper by default); D) Web API (Client Portal).

> I agree with C, ib_async and paper trading by default. Also make sure we can reset our
> portfolio budget in paper trading.
> I will also wnat an interface fo rou platform, I found using the CLI was too clumsy as the only
> input and control mechanism.

## Q6. What kind of interface do you want? Any preference about writing JavaScript?

- Asked: 2026-12-04 21:59
- Answered: 2026-12-04 22:09
- Options: A) local web dashboard in Python (recommended); B) desktop app; C) terminal
  dashboard; D) quick-prototype tool such as Streamlit.

> I like the web interface but the backend must be totally independant from the web interface.
> That is a good solution. I do not want to have a heavy front end in HTML, CSS or Javascript,
> I would prefer that most of the work be done in the backend. FastAPI is fine for this, I don't
> like Streamlit so don't use it)
> An example of what I am worried aboit, is replays, must grab data from the backend with APIs
> or Streamed data (whicever is most appropriate for teh browser capabilities). I also want to be
> able to eventually (but not now) a desktop app tht could communicate with teh same bacjend, or
> have multiple front ends running in parallel.
> I would even consider, deploying my IBKR and backend to a dedicated machine on the network and
> have multiple browsers connect to it.

## Q6 addendum

- Answered: 2026-12-04 22:16

> For question 6, keep a note that a command line CLI could also be developped later. So backend
> services must not supply fornt end features.

## Q7. What must the account view show? More than one account, or both CAD and USD?

- Asked: 2026-12-04 22:09
- Answered: 2026-12-04 22:16
- Options: A) essentials; B) essentials plus risk (recommended for version 1);
  C) B plus performance; D) own list.

> B on the main screen, with C as a separate performance page. Yes we will keep a trading log
> with some way of adding notes so we can leanr for our past. Only one account is required, but
> CAD and USD would be required. Maybe also add a projected conversion ratio for CAD to USD and
> ISD to CAD based on the days rates (no need for real time rates, rates at the time of display
> is sufficient)

("ISD" read as USD.)

## Q8. How much are you willing to lose on a single trade? Starting virtual budget?

- Asked: 2026-12-04 22:16
- Answered: 2026-12-04 22:20
- Options: A) 0.5%; B) 1%; C) 2%; D) own value. Recommended: 0.5% while a strategy is
  unproven, up to 1% after backtests and paper results support it.

> So default should be 1% with a configuration option to change it. The trading journal must keep
> this setting as it might change between trading sessions. Virtual budget should reset to 5000$
> (but this should also be a parameter the user can change)

## Q9. What limits should protect the whole account?

- Asked: 2026-12-04 22:20
- Answered: 2026-12-04 22:22
- Options: A) tight; B) balanced: 3% daily loss limit, 3 open positions, 40% maximum in one
  position (recommended); C) aggressive; D) own values. Suggested behaviour at the daily limit:
  block new entries, cancel unfilled entry orders, keep protective stops, no automatic selling.

> 5000 USD is good.
> Balanced id good, daily limts are also good as suggested.

## Q10. How should a trade be protected and closed? Long only, or short selling too?

- Asked: 2026-12-04 22:22
- Answered: 2026-12-04 22:28
- Options: A) fixed bracket; B) trailing stop; C) bracket then trail; D) scale out.
  Recommended: A and B first, then C and D; long only for version 1.

> A and B are my choices, but I really want to have options in the future, so design for C and D
> eventually.
> Protective stops at IBKR are a good ideam I don't know this featrue, so we will need to
> document it properly in the PRD.
> I want to design for Long and Short, but BY DEFAULT we only trade LONG positions (design
> should include SHORTING but will not be implemented at first)
>
> When I mention implemented later, keep these features in the PRD but in a sections for teh
> futur so we have as clear as possible requirements for or development process.

## Q11. How should the platform handle commissions? Which plan is your account on?

- Asked: 2026-12-04 22:28
- Answered: 2026-12-04 22:33
- Options: A) model Fixed only; B) model Tiered only; C) configurable plans, estimated before
  approval and in backtests, actual commission recorded after each fill (recommended);
  D) record actual commissions only.

> Please add references to IBKR documentation in the PRD whenever possible.
> Question 11: C is my answer. We need to keep these features configurable.
> Let's set by default the Fixed commission mode, we will change it as needed.

## Q12. Which strategy should we build first? Close the same day, or hold overnight?

- Asked: 2026-12-04 22:33
- Answered: 2026-12-04 22:40
- Options: A) gap-up momentum (recommended); B) opening range breakout; C) trend pullback;
  D) own strategy.

> I comfirm these : net reward-to-risk display and the 10% cost warnin
> Question 12: Let's eep Gap-up momentum.
> But slippeage is an important issue, please dig on this also for backtesting.
> For position close, I would like to make this a parameter in the strategy.
> This will be an important point. Stratgey definition, must be simple, intercative is possible
> (minimal coding) and each startgy definition must be saveable.
> Later we will implement multiple strategies and strategy selection based on market reality
> (this is an idea not defined yet, but you will hel me define it later on)

## Q13. Which stocks should qualify for the gap-up scan? Include ETFs?

- Asked: 2026-12-04 22:40
- Answered: 2026-12-04 22:44
- Options (price / gap / average volume / pre-market volume / spread):
  A) $10-100, 3%, 1,000,000, 100,000, 0.2%;
  B) $3-50, 4%, 500,000, 100,000, 0.5% (recommended);
  C) $1-20, 10%, 200,000, 50,000, 1.5%; D) own values.

> B for default, but as always ranges must be parameters to be changed as the user wants (with
> proper warning when too agressive)

ETF question not answered.

## Q14. What should trigger the entry? Do you agree with the three rules?

- Asked: 2026-12-04 22:44
- Answered: 2026-12-04 22:46
- Options: A) opening range breakout (recommended); B) pre-market high breakout; C) pullback
  to VWAP; D) at the open. Recommended rules: no new entries after 11:00 ET, one attempt per
  stock per day, a maximum entry price above the trigger. B and C could be added later.

> ok for A and I accept your recommendations.

## Q15. How should a gap-up trade exit by default?

- Asked: 2026-12-04 22:46
- Answered: 2026-12-04 22:47
- Options: A) bracket at 2R, close at 15:55 ET (recommended); B) trailing stop, close at
  15:55 ET; C) bracket at 2R, may hold overnight; D) own rules.

> Let's use A, but I would like to be able to ventually implement a trailing stop loss

## Q16. How should you approve a breakout trade?

- Asked: 2026-12-04 22:47
- Answered: 2026-12-04 22:49
- Options: A) approve in advance (recommended); B) approve at the breakout; C) approve the
  watchlist once; D) selectable per strategy. Recommended: A first, designed to allow D, with
  unfilled orders cancelled at 11:00 ET, armed orders counting toward limits, and full details
  on each proposal.

> Do ot postpone teh trailing stop loss yet.
> Question 16: A Approve in advance. but your recommendationis accepted

## Q17. Where should historical data come from? What monthly data budget later?

- Asked: 2026-12-04 22:49
- Answered: 2026-12-04 22:57
- Options: A) IBKR only; B) IBKR now, paid provider when backtesting seriously (recommended);
  C) paid provider from the start; D) free sources only.

> B is my preferred option. But I also have minute historical data for some stocks that cover a
> few years. They are stored in this account
> https://github.com/MapleFrogStudio
> The repos are called DATA-2026-10. One repo per month.
> The filename is teh date the data was collected for the previous day, so some file for the month
> contain data from the previous month's last. It can be used for low quality backtests as an
> optional feature. Make sur to have some parameters so we can enter the path of a folder where
> the data will saved/downloaded or even if possible retreived directly from the github repo.
> Only condition it is raw data and may be missing dates, may have duplicates, etc...
> Eventually we will buy some good quality data, but let's start with our low quality data and
> what is available on IBKR.
> Budget for later is not decided yet. We will ook into this later on during design when the issue
> comes up and becomes a blocking requirement.

## Q18. Which sessions should the first version handle?

- Asked: 2026-12-04 22:57
- Answered: 2026-12-04 23:08
- Options: A) regular-hours trading with pre-market and regular scan (recommended); B) add
  pre-market and after-hours trading; C) add overnight; D) regular hours only, no pre-market
  data. Also asked whether extended and overnight trading can move to later, since question 4
  had included overnight hours in the first US build.

> A for version 1, designed for B and C
> move extended and overnight trading to later,

## Q19. Where should the scanner find candidates? Do you accept the three suggestions?

- Asked: 2026-12-04 23:08
- Answered: 2026-12-04 23:14 (the same answer was received again 2026-12-05 09:59)
- Options: A) IBKR scanner only; B) own watchlist; C) both, selectable (recommended);
  D) full-market scan from a paid provider. Suggestions: refresh during pre-market with a final
  list at 09:30 and proposals at 09:35; save every scan result; exclusion lists.

> C and your suggestions

## Q20. What should a backtest do first? Should the checklist warn or block?

- Asked: 2026-12-05 09:59
- Answered: 2026-12-05 10:03
- Options: A) single run; B) plus visual replay; C) plus validation (recommended); D) plus
  automatic optimisation. Recommended: build in that order, share strategy code between
  backtest, replay and paper trading, and use a checklist that warns.

> Ok for C with you recommendations. But as always everything should be parametrized.

## Q21. Do these modules match how you want to work? Is any module missing?

- Asked: 2026-12-05 10:03
- Answered: 2026-12-05 10:12
- Options: A) one repository, one backend program with separate packages, separate web client
  (recommended, with SQLite, Parquet, YAML and pytest); B) several services; C) fewer, larger
  modules; D) own changes.

> Yes I agree with A.
> Make sure the Web interface is independant, SO I can replace with other solutions or even add
> other input tools.
> Should we consider haveing an MCP Gateway to help AI tools connect?

## Q22. What should AI tools be allowed to do? MCP in version 1 or later?

- Asked: 2026-12-05 10:12
- Answered: 2026-12-05 10:16
- Options: A) read only; B) read and research (recommended); C) propose trades; D) place trades.
  Recommended safeguards: off by default, own credentials and permissions, no trade approval or
  risk limit changes, log every AI request.

> Question 22: Read and Research is good, but I want to move towards C in the futur. Gateway Off
> by default is a good idea, seperate credentials for AI Agents is good, logging is also good.
> Risk override must not be available in the MCP Server I agree.

Version 1 or later: not answered.

## Q23. In what order should we build it?

- Asked: 2026-12-05 10:16
- Answered: 2026-12-05 10:25
- Options: A) trading first; B) research first; C) thin end-to-end slice (recommended); D) own
  order. Also asked about building MCP after the core platform.

> I would prefer strating with the portfolio where we can view our account information and
> corresponding Web interface.
> Then going to scans
> Then implementing a strategy (without backtest in first version)
> And journal entries
>
> After that we can decide later.
> I think the foundation is necessary for project sturcture and python tests, I would also want a
> setup section that updates our config files.
> What do think?
> I would like to rapidely get a minimal trading app, then we can build iterativey the rest.
>
> Also I wish to have clear branches for every changes so I can manage merging into NewStart
> (NewStart will be our stable version).
> We will not use main in the short term.
> Give you opinion, then we will decide on a plab if you are finished grilling me.

## Q23 follow-up. Proposed milestones M0 to M4

- Answered: 2026-12-05 10:30

> Your proposed milestonesa re accepted. But before goinf to question 24,
> Explain how the simulated broker will work from a high level pont of view. Does it replicate
> IBKR or is it a simple simulation with it's own API calls?

## Q24. Should the first minimal app place paper orders, and when?

- Asked: 2026-12-05 10:25 (explained again at 10:30, 10:38 and 10:39)
- Answered: 2026-12-05 10:41
- Options: A) keep M0 to M4, first order in M4 (recommended); B) stop at M3; C) add an early
  bracket order test after M1.

> Ok let's chnge the order. I would like to be able to place a paper trade rapidly. So Move M4
> directly after M1.
> Then M2, M3, and later.
> Where does the broker simulator enter the Milestones?

## Q24 follow-up. Visibility on the broker simulator

- Answered: 2026-12-05 10:44

> Before accepting this pan, I would like to have more visibility on Broker simulator
> developmenet and design. Let's make sure in th emilestones we seperate simulator updates as
> theu come up in the milestones.

## Q25. What prices should fill orders in the simulator?

- Asked: 2026-12-05 10:44 (explained again at 10:47)
- Answered: 2026-12-05 10:53
- Options: A) scripted prices; B) replay of own minute data; C) scripted first, own data later
  (recommended).

> Ho I see I hadn't thought of it this way.
> So we will change how we build this.
> Let's build M0, M1, M2 first so we can connect with IBKR and place paper trades.
> After this we will build the simulator with an import data feature (the import will manage
> duplicates and log errors for data anlysis)
> The simulator will have the following:
> Import data (with duplicate managent), Simulate time (so we do replays with our downloaded
> data, data quality analysis so we have visibiliy on bad raw data)
> After taht we will go in the more advanced features.
>
> Update our discussion to reflect this un the PRD and other documents

## Q25 follow-up. Test stand-ins and branch names

- Answered: 2026-12-05 10:58

> This is not necssary short term : Test stand-ins: tiny fake broker responses so risk and order
> logic can be tested without TWS. This isn't the simulator.
> I will test when markets are open, when the simulator will be available later, then we will
> adapt our testing periods (do not worry too much about weekend and offhours I will et you know
> when it becomes a problem)
> One adjustment for branches, I woul dlike to use this format
> Fresh/category/branchname (where Fresh is constant, category is docs, featrue, etc...,
> branchname is what you already do.

("featrue" read as feature.)

## Planning requirements (before the M0 plan)

- Prompted by: how the task plan is produced (asked by the user 2026-12-05 11:00)
- Answered: 2026-12-05 11:11

> I want the plan to always link tasks with the Milestone reference and feature documented.
> As we build the tool, make tonsure to have a docs section that will document usage so a new
> user can learn how to use our solution. I don't want this as after thought but as part of our
> coding practices/project practices

## M0 plan decisions (D1 to D6) and versioning

- Asked: 2026-12-05 (in the M0 plan, after "Go" at 14:26)
- Answered: 2026-12-05 17:03

> D1 : 3.13 (if there are no imcompatibilities with ib_async)
> D2: PIP and venv with TOML config
> D3: Plain HTML and a little Javascript (CSS is also a good idea on this)
> D4: Local computer only
> D5: SHown only on the HTML page
> D6: I would to use brotools for the pacjage name and keep BroTraders as a more generic project
> name (the UI can use the Name Bro Traders)
>
> Proposed layout is fine
>
> Include a version naming scheme using major.minor.build, start with 0.0.1. Then when working
> on Milestone tasks increase only the build version (should we use a multi-part build
> versionning? I think this might be oevrkill)
>
> Update this branch with my responses (m0-plan) no need to create a new branch for the moment

## M0 plan follow-up: where version rules belong

- Answered: 2026-12-05 17:09

> I think instructions on version numebr shoul dgo in the PRD not this specific PLAN.

## M0 plan follow-up: milestone and live release version numbers

- Asked: 2026-12-05 17:09
- Answered: 2026-12-05 17:12
- Question: accept that finishing a milestone raises the minor number (M0 gives `0.1.0`) and
  live trading gives `1.0.0`?

> I accept!

## Branch naming rule: milestone and task ID

- Answered: 2026-12-05 17:14

> Can you add a new rule, when naming branches I would like to see the the Milestoen and Task id
> inthe banch name for that task

## Start of M0 coding

- Answered: 2026-12-05 17:20

> We have finished planning the tasks for Milestone 0
> Let's build it so I can download it, install and test it.
> Code only one task at a time, we will go through them one by one as I test each
>
> Ask for acces to github again So i can confirm.

## M0-T2: settings warning limits

- Answered: 2026-12-05 17:43

> Let's build M0-T2 (settings). Keep the proposed warning limits
>
> | Warn when | Proposed | Default |
> |---|---|---|
> | Risk per trade is above | 2% | 1% |
> | Daily loss limit is above | 6% | 3% |
> | Open positions are more than | 5 | 3 |
> | One position is more than | 50% | 40% |

## M0-T2 accepted, start of the next task

- Answered: 2026-12-05 21:28

> Ok this is fine.
> I just merged this change to main.
> Proceed with th enext step

Note: the merge is in `NewStart` (pull request #9). `main` is unchanged.

## M0-T4: broker interface review

- Answered: 2026-12-05 21:41
- Questions: (1) is anything missing for the M1 account view? (2) are any order types
  missing? (3) can `place_order` keep allowing orders without a stop?

> 1. nn everything seems good
> 2. No for now it is  plenty
> 3. place_order must keep allowing orders without a stop.

## Start of M0-T3

- Answered: 2026-12-05 21:45

> yes do M0-T3


## Start of M0-T6 and finish of M0

- Answered: 2026-12-06 18:59

> Excellent work done in this project. Thank you.
> Now finish developping M0 and tes rest of the tasks defined.
> I have merged the latest code in NewStart and everything has been tested on Windows11.
> You can start from this branch to finish M0.
> Once finished, push it to a new branch as our definitions state.

Note: the only task left in M0 was M0-T6 (the web setup page). The branch is
`Fresh/feature/M0-T6-web-setup`, from `NewStart`.

## M0 finished

- Answered: 2026-12-06 20:28

> We are finished for M0. What are the next steps for M1?

## M1-Q1. What counts against the virtual budget?

- Answered: 2026-12-06 20:35
- Options: A) everything in the paper account (recommended); B) only trades placed by the
  platform; C) chosen per position.

> A.

## M1-Q2. Does the virtual budget change with results?

- Answered: 2026-12-06 20:36
- Options: A) it follows results (recommended); B) it stays fixed; C) selectable.

> A. With the manual adjustment.

## M1-Q3. How does the account screen stay up to date?

- Answered: 2026-12-06 20:38
- Options: A) live updates (recommended); B) automatic refresh; C) refresh button only.

> A.

## M1-Q4. When does the platform connect to IBKR?

- Answered: 2026-12-06 20:39
- Options: A) automatically, with buttons (recommended); B) only on request; C) selectable.

> A.

## M1: rules in section 3 of the plan

- Answered: 2026-12-06 20:45

> I agree with wit your proposed rules for section 3.I will now go merge the two branches.

## Start of M1-T1

- Answered: 2026-12-06 21:11

> Start work on T1-M1
