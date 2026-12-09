# TradeForge form control inventory

Source locations captured before migration. Mapped controls have one entry per JSX declaration. A declaration inside a loop can render multiple fields.

## Application

| Source in frontend/src | Control | Label or binding |
| --- | --- | --- |
| App.tsx:852 | Select | Broker instrument |
| App.tsx:863 | select | Resume saved replay |
| App.tsx:882 | Select | {forexSymbol} |
| App.tsx:882 | Select | Market data source |
| App.tsx:944 | select | Primary instrument |
| App.tsx:968 | search | Search drawing tools |
| App.tsx:1043 | Select | Market data source |
| App.tsx:1043 | Select | Chart layout |
| App.tsx:1068 | checkbox | {name==='Replay'?replayLinked:value==='on'} |
| App.tsx:1087 | search | {indicator.search} |
| App.tsx:1143 | Select | SMT comparison |
| App.tsx:1144 | checkbox | {showSmt==='on'} |
| App.tsx:1149 | Select | SMT comparison mode |
| App.tsx:1159 | number | {value} |
| App.tsx:1342 | TextArea | Reason for passing |
| App.tsx:1347 | TextField | Realized P&L (USD) |
| App.tsx:1347 | TextField | Result in R |
| App.tsx:1347 | TextArea | Review notes |
| App.tsx:1349 | checkbox | {guided} |
| App.tsx:1354 | Select | {plan.symbol} |
| App.tsx:1354 | Select | {plan.direction} |
| App.tsx:1354 | Select | {plan.timeframe} |
| App.tsx:1355 | TextField | Strategy / model |
| App.tsx:1355 | Select | {plan.session} |
| App.tsx:1359 | TextArea | Reason to pass |
| App.tsx:1372 | TextArea | {`${String(index+1).padStart(2,'0')} · ${key.charAt(0).toUpperCase()+key.slice(1)}`} |
| App.tsx:1373 | TextArea | Management plan |
| App.tsx:1376 | TextField | Entry |
| App.tsx:1376 | TextField | Stop |
| App.tsx:1376 | TextField | Target |
| App.tsx:1377 | TextField | Equity USD |
| App.tsx:1377 | TextField | Risk % (max 2) |
| App.tsx:1377 | TextField | Pip value / lot USD |
| App.tsx:1413 | select | {chosen} |
| App.tsx:1414 | textarea | {'{\n "package_id": "PKG-...",\n "assessment": "INSUFFICIENT_DATA",\n "findings": []\n}'} |
| App.tsx:1462 | Select | {symbol} |
| App.tsx:1462 | Select | {timeframe} |
| App.tsx:1462 | Select | {source} |
| App.tsx:1462 | select | {tick?.id??""} |
| App.tsx:1465 | number | {slippage} |
| App.tsx:1465 | number | {commission} |
| App.tsx:1465 | number | {maxGap} |
| App.tsx:1471 | select | Open saved run |
| App.tsx:1474 | select | Compare with |
| App.tsx:1545 | Select | {kind} |
| App.tsx:1545 | TextField | Title |
| App.tsx:1545 | TextField | Tags (comma separated) |
| App.tsx:1545 | TextArea | Observation / explanation |
| App.tsx:1555 | select | {filterLabels[k]} |
| App.tsx:1559 | text | {filters.q} |
| App.tsx:1617 | file |  |
| App.tsx:1621 | select | {inspected?.id??''} |
| App.tsx:1628 | Select | {symbol} |
| App.tsx:1628 | Select | {timeframe} |
| App.tsx:1629 | date | {day} |
| App.tsx:1629 | number | {hour} |
| App.tsx:1629 | file |  |
| App.tsx:1634 | TimezonePicker |  |
| App.tsx:1634 | select | Workspace density |
| ArchiveReplay.tsx:63 | select | Inspection pane |
| ArchiveReplay.tsx:69 | range | {sliderIndex} |
| ArchiveSmtWatch.tsx:24 | select | M5 BID partition |
| ArchiveSmtWatch.tsx:35 | datetime-local | {start} |
| ArchiveSmtWatch.tsx:36 | datetime-local | {end} |
| ArrivalPanel.tsx:159 | text | {symbols} |
| ArrivalPanel.tsx:160 | select | Capture timeframe |
| ArrivalPanel.tsx:163 | select | Market hours |
| ArrivalPanel.tsx:188 | select | Availability mode |
| ArrivalPanel.tsx:197 | select | Primary frozen evidence |
| ArrivalPanel.tsx:211 | select | Comparison frozen evidence |
| ArrivalPanel.tsx:217 | number | {delay} |
| ArrivalPanel.tsx:219 | number | {secondDelay} |
| ArrivalPanel.tsx:222 | number | Frozen cutoff |
| ChartOverlayEvidence.tsx:42 | select | Layer |
| ChartOverlayEvidence.tsx:45 | checkbox | {onCandle} |
| ChartOverlayEvidence.tsx:47 | select | Annotation |
| CommandPalette.tsx:17 | select | Command palette |
| CommandPalette.tsx:103 | text | {query} |
| DecisionReview.tsx:91 | textarea | {assessment} |
| DecisionReview.tsx:107 | select | {classification} |
| DecisionReview.tsx:108 | text | {objective} |
| DecisionReview.tsx:109 | date | {due} |
| Drawings.tsx:353 | color | New drawing color |
| Drawings.tsx:354 | checkbox | Snap to wick |
| Drawings.tsx:365 | text | Label |
| Drawings.tsx:367 | color | Color |
| ForexCoverage.tsx:88 | date | {start} |
| ForexCoverage.tsx:89 | date | {end} |
| ForexCoverage.tsx:99 | select | UTC day |
| ForexCoverage.tsx:115 | select | Import instrument |
| ForexCoverage.tsx:117 | file |  |
| FrozenSmtReceipt.tsx:87 | select | Recorded SMT family |
| HistoricalResearch.tsx:150 | select | Strategy version |
| HistoricalResearch.tsx:153 | select | Frozen source |
| HistoricalResearch.tsx:157 | textarea | {parts} |
| HistoricalResearch.tsx:158 | datetime-local | {warmup} |
| HistoricalResearch.tsx:159 | datetime-local | {start} |
| HistoricalResearch.tsx:160 | datetime-local | {end} |
| HistoricalResearch.tsx:161 | select | Rearm policy |
| HistoricalResearch.tsx:166 | text | {alias} |
| HistoricalResearch.tsx:167 | number | {maxAttempts} |
| HistoricalResearch.tsx:175 | select | Saved historical run |
| IndicatorPanel.tsx:144 | SearchableDropdowns |  |
| LearningDrill.tsx:66 | radio | {option.id} |
| LearningDrill.tsx:70 | textarea | {explanation} |
| LondonSetup.tsx:39 | date | {first} |
| LondonSetup.tsx:40 | date | {last} |
| LondonSetup.tsx:60 | checkbox | {sweep} |
| MonthReplay.tsx:71 | month | {month} |
| MonthReplay.tsx:82 | select | Pinned monthly session |
| PlanHistory.tsx:27 | select | {value} |
| PlanPaper.tsx:67 | datetime-local | {at} |
| PlanPaper.tsx:68 | number | {quantity} |
| RecordedPackageReview.tsx:62 | text | {cutoff} |
| RecordedPackageReview.tsx:67 | select | Saved evidence package |
| RecordedPackageReview.tsx:80 | textarea | {input} |
| RecordedPackageReview.tsx:83 | file |  |
| RecordedPackageReview.tsx:85 | select | {review} |
| RecordedPackageReview.tsx:93 | select | Operator decision |
| RecordedPackageReview.tsx:94 | text | {rationale} |
| RecordedReplay.tsx:59 | select | Recorded session and layout |
| RecordedReplay.tsx:63 | select | Inspect saved checkpoint |
| RecordedReplay.tsx:67 | datetime-local | {through} |
| ReplayConfluenceEvidence.tsx:123 | select | Confluence receipt |
| ReplayConfluenceEvidence.tsx:161 | datetime-local | {draft} |
| ReplayControls.tsx:156 | select | Playback clock |
| ReplayControls.tsx:159 | select | Speed |
| ReplayControls.tsx:160 | range | {index} |
| ReplayControls.tsx:163 | datetime-local | {jump} |
| ReplayControls.tsx:172 | select | Jump to event |
| ReplayControls.tsx:187 | select | Bookmarks |
| ReplayCrtEvidence.tsx:41 | select | CRT chart pane |
| ReplayCrtEvidence.tsx:68 | datetime-local | {draft} |
| ReplayCrtEvidence.tsx:126 | select | CRT H1 reference |
| ReplayH1Evidence.tsx:62 | select | H1 chart pane |
| ReplayH1Evidence.tsx:88 | date | {utc(selectedDay).slice(0, 10)} |
| ReplayH1Evidence.tsx:93 | select | H1 interval |
| ReplayStructureEvidence.tsx:34 | select | Event chart pane |
| ReplayStructureEvidence.tsx:75 | select | Replay event |
| ReplayZoneEvidence.tsx:30 | select | Zone chart pane |
| ReplayZoneEvidence.tsx:35 | select | Zone mitigation |
| ReplayZoneEvidence.tsx:75 | select | Replay zone |
| SavedRange.tsx:24 | date | {from} |
| SavedRange.tsx:25 | time | {fromTime} |
| SavedRange.tsx:26 | date | {until} |
| SavedRange.tsx:27 | time | {untilTime} |
| SearchableDropdowns.tsx:95 | button | {label} |
| SearchableDropdowns.tsx:216 | text | {'Search '+label} |
| SearchableDropdowns.tsx:240 | div | {label} |
| SessionIntelligence.tsx:86 | text | {hours} |
| SessionIntelligence.tsx:91 | checkbox | {showLevels==='on'} |
| SessionIntelligence.tsx:97 | text | {kill} |
| SessionIntelligence.tsx:99 | checkbox | {overlay==='on'} |
| SignalExplorer.tsx:117 | select | {draft[key]} |
| SignalExplorer.tsx:131 | select | Saved scans |
| SignalExplorer.tsx:139 | text | e.g. SIG-2024 or EURUSD |
| SignalExplorer.tsx:140 | text | EURUSD |
| SignalExplorer.tsx:145 | datetime-local | {draft.start} |
| SignalExplorer.tsx:146 | datetime-local | {draft.end} |
| SignalExplorer.tsx:149 | select | Transition order |
| SignalExplorer.tsx:150 | select | Columns |
| SignalExplorer.tsx:152 | text | {name} |
| SignalExplorer.tsx:354 | select | {snapshot??''} |
| SignalExplorer.tsx:370 | checkbox | {showLines} |
| SimulationEvidence.tsx:71 | select | Inspect a trade |
| SmtMonitor.tsx:69 | select | SMT evidence mode |
| StatementReconciliation.tsx:27 | file |  |
| StatementReconciliation.tsx:29 | select | Reporting period and revision |
| StrategyBuilder.tsx:222 | text | {definition.name} |
| StrategyBuilder.tsx:225 | textarea | {definition.description} |
| StrategyEvaluation.tsx:138 | datetime-local | {warmup} |
| StrategyEvaluation.tsx:139 | datetime-local | {start} |
| StrategyEvaluation.tsx:141 | datetime-local | {cutoff} |
| StrategyPolicies.tsx:18 | NumberField | {label+' modeled delay (seconds)'} |
| StrategyPolicies.tsx:35 | text | {scope.calendar.timezone} |
| StrategyPolicies.tsx:38 | time | {scope.calendar[name]} |
| StrategyPolicies.tsx:73 | NumberField | Candidate limit |
| StrategyPolicies.tsx:96 | NumberField | Fixed absolute entry price |
| StrategyPolicies.tsx:118 | NumberField | {label} |
| StrategyPolicies.tsx:120 | NumberField | {role+' instrument risk cap (%)'} |
| StrategyPolicies.tsx:134 | NumberField | {fieldName(key)} |
| StrategyPolicies.tsx:138 | NumberField | Initial stop distance (pips) |
| StrategyPolicies.tsx:140 | NumberField | Target (R multiple) |
| StrategyPolicies.tsx:142 | NumberField | Break-even (R multiple) |
| StrategyPolicies.tsx:144 | NumberField | Trailing stop (pips) |
| StrategyPolicies.tsx:147 | NumberField | Partial exit at (R multiple) |
| StrategyPolicies.tsx:149 | NumberField | Partial exit size (%) |
| StrategyRules.tsx:13 | number | {value??''} |
| StrategyRules.tsx:18 | select | {value} |
| StrategyRules.tsx:27 | NumberField | {label+' count'} |
| StrategyRules.tsx:38 | select | {unsupported?'__unsupported__':String(value??'')} |
| StrategyRules.tsx:44 | checkbox | {value===true} |
| StrategyRules.tsx:45 | NumberField | {name} |
| StrategyRules.tsx:47 | text | {typeof value==='string'?value:''} |
| StrategyRules.tsx:115 | NumberField | Expected price |
| StrategyRules.tsx:124 | text | {node.alias??''} |
| StrategyRules.tsx:131 | NumberField | Evidence age in seconds |
| StrictSmtEvidence.tsx:61 | select | Shared SMT market hours |
| TerminalSurface.tsx:56 | text | {kind==='setup'?'london-cisd':undefined} |
| TerminalSurface.tsx:59 | checkbox | {value.includes('checked-'+item)} |
| TerminalSurface.tsx:87 | TextArea | Reason to pass |
| TradeJournalAnalytics.tsx:460 | select | Filter by session |
| TradeJournalAnalytics.tsx:478 | select | Filter by instrument |
| TradeJournalAnalytics.tsx:496 | select | Filter by outcome |
| TradeJournalAnalytics.tsx:515 | search | Search decision logs |
| WatchlistMarketDepth.tsx:111 | search | Filter instruments |
| WatchlistMarketDepth.tsx:114 | select | Sort watchlist |
| WorkspacePanels.tsx:209 | select | {item.label+' size'} |
| WorkspacePanels.tsx:222 | checkbox | {'Show '+item.label} |
| WorkspacePanels.tsx:244 | checkbox | {'Show '+item.label} |
| WorkspacePanels.tsx:246 | select | {item.label+' position'} |
| WorkspacePresets.tsx:117 | text | {name} |
| WorkspacePresets.tsx:119 | file |  |
| WorkspacePresets.tsx:139 | text | {newName} |
| candleColors.tsx:38 | color | {label} |
| catalog-main.tsx:139 | Select | Timeframe |
| catalog-main.tsx:146 | Select | Saved dataset |
| catalog-main.tsx:158 | TextField | MT5 symbol |
| catalog-main.tsx:159 | TextField | From (UTC) |
| catalog-main.tsx:160 | TextField | Until (UTC, exclusive) |
| catalog-main.tsx:177 | SearchableDropdowns |  |
| chartViews.tsx:86 | Select | {`View ${number} instrument`} |
| chartViews.tsx:90 | Select | {`View ${number} timeframe`} |
| components.tsx:30 | select | {label} |
| components.tsx:991 | Select | Comparison placement |
| components.tsx:1055 | {type} | {placeholder} |
| components.tsx:1058 | textarea | {placeholder} |
| indicators.tsx:473 | select | context policy |
| indicators.tsx:488 | select | Evidence timing policy |
| indicators.tsx:495 | MultiChoiceField | Add indicator |
| indicators.tsx:508 | number | {String(primary.period)} |
| indicators.tsx:523 | number | {String(definition.period)} |
| indicators.tsx:526 | text | {session.timezone} |
| indicators.tsx:527 | time | {session.start} |
| indicators.tsx:528 | time | {session.end} |
| indicators.tsx:545 | select | Structure algorithm |
| indicators.tsx:550 | select | Structure market schedule |
| indicators.tsx:557 | text | {market.timezone??"America/New_York"} |
| indicators.tsx:559 | time | {market.sunday_open??"17:00"} |
| indicators.tsx:561 | time | {market.friday_close??"17:00"} |
| indicators.tsx:566 | number | {rules[key]} |
| indicators.tsx:570 | datetime-local | {rules.history_start!=null?new Date(rules.history_start*1000).toISOString().slice(0,16):""} |
| indicators.tsx:574 | select | Pivot price |
| indicators.tsx:578 | select | Pivot ties |
| indicators.tsx:581 | checkbox | {rules.wick_candidates} |
| indicators.tsx:584 | checkbox | {visibility[key]} |
| indicators.tsx:649 | number | {rules[key]} |
| indicators.tsx:654 | checkbox | {liquidVisibility[key]} |
| indicators.tsx:721 | select | CRT reference timeframe |
| indicators.tsx:725 | datetime-local | {rules.history_start===null?"":utc(rules.history_start).slice(0,16)} |
| indicators.tsx:728 | select | CRT reference source |
| indicators.tsx:732 | datetime-local | {rules.reference_start===null?"":utc(rules.reference_start).slice(0,16)} |
| indicators.tsx:735 | text | {rules.daily_timezone} |
| indicators.tsx:736 | time | {rules.daily_boundary} |
| indicators.tsx:738 | select | CRT market schedule |
| indicators.tsx:742 | text | {schedule.timezone??"America/New_York"} |
| indicators.tsx:743 | time | {schedule.sunday_open??"17:00"} |
| indicators.tsx:744 | time | {schedule.friday_close??"17:00"} |
| indicators.tsx:746 | number | {rules[key]} |
| indicators.tsx:749 | select | CRT close invalidation |
| indicators.tsx:752 | checkbox | {rules.include_context} |
| indicators.tsx:754 | checkbox | {rangeVisibility[key]} |
| indicators.tsx:805 | number | {rules[key]} |
| indicators.tsx:810 | select | OB geometry |
| indicators.tsx:812 | select | OB mitigation |
| indicators.tsx:814 | checkbox | {rules.allow_choch} |
| indicators.tsx:816 | checkbox | {rules.include_context} |
| indicators.tsx:820 | checkbox | {blockVisibility[key]} |
| indicators.tsx:880 | number | {rules[key]} |
| indicators.tsx:883 | number | {tick?.size\|\|""} |
| indicators.tsx:886 | text | {tick?.reference??""} |
| indicators.tsx:890 | datetime-local | {rules.history_start!=null?new Date(rules.history_start*1000).toISOString().slice(0,16):""} |
| indicators.tsx:894 | select | FVG displacement |
| indicators.tsx:897 | select | FVG mitigation |
| indicators.tsx:900 | select | FVG market schedule |
| indicators.tsx:904 | text | {schedule.timezone??"America/New_York"} |
| indicators.tsx:905 | time | {schedule.sunday_open??"17:00"} |
| indicators.tsx:906 | time | {schedule.friday_close??"17:00"} |
| indicators.tsx:908 | checkbox | {gapVisibility[key]} |
| indicators.tsx:941 | select | Market schedule |
| indicators.tsx:948 | text | {schedule.timezone ?? "America/New_York"} |
| indicators.tsx:950 | time | {schedule.sunday_open ?? "17:00"} |
| indicators.tsx:952 | time | {schedule.friday_close ?? "17:00"} |
| main.tsx:11 | SearchableDropdowns |  |
| timezone.tsx:30 | search | {query} |
| timezone.tsx:31 | select | {preference} |
| StrategyBuilder.tsx:36 | Choice | "Anchor condition" |
| StrategyBuilder.tsx:38 | Choice | "Related condition" |
| StrategyBuilder.tsx:40 | Choice | "Availability relation" |
| StrategyBuilder.tsx:69 | Choice | "Compare from" |
| StrategyBuilder.tsx:70 | Choice | "Compare to" |
| StrategyEvaluation.tsx:129 | Choice | "Saved evaluation" |
| StrategyEvaluation.tsx:134 | Choice | "Approved data selection" |
| StrategyPolicies.tsx:15 | Choice | {label+' symbol'} |
| StrategyPolicies.tsx:16 | Choice | {label+' source'} |
| StrategyPolicies.tsx:17 | Choice | {label+' basis'} |
| StrategyPolicies.tsx:27 | Choice | "Evaluation purpose" |
| StrategyPolicies.tsx:29 | Choice | {name[0].toUpperCase()+name.slice(1)+' timeframe'} |
| StrategyPolicies.tsx:32 | Choice | "Market calendar" |
| StrategyPolicies.tsx:66 | Choice | "Context activation" |
| StrategyPolicies.tsx:71 | Choice | "Expiry origin" |
| StrategyPolicies.tsx:75 | Choice | "Tracked CRT family" |
| StrategyPolicies.tsx:89 | Choice | "Traded instrument" |
| StrategyPolicies.tsx:91 | Choice | "Trade direction" |
| StrategyPolicies.tsx:93 | Choice | "Entry intent" |
| StrategyPolicies.tsx:100 | Choice | "Entry price basis" |
| StrategyPolicies.tsx:103 | Choice | "Earliest execution" |
| StrategyPolicies.tsx:130 | Choice | "Execution price basis" |
| StrategyPolicies.tsx:132 | Choice | "Intrabar ambiguity" |
| StrategyRules.tsx:25 | Choice | {label+' unit'} |
| StrategyRules.tsx:29 | Choice | {label+' timeframe'} |
| StrategyRules.tsx:68 | Choice | "Indicator type" |
| StrategyRules.tsx:70 | Choice | "Instrument role" |
| StrategyRules.tsx:71 | Choice | "Indicator timeframe" |
| StrategyRules.tsx:72 | Choice | {kind+' producer'} |
| StrategyRules.tsx:106 | Choice | "Rule dependency" |
| StrategyRules.tsx:110 | Choice | "Observation" |
| StrategyRules.tsx:113 | Choice | "Comparison operator" |
| StrategyRules.tsx:114 | Choice | "Expected value" |
| StrategyRules.tsx:117 | Choice | "Evidence state" |
| StrategyRules.tsx:120 | Choice | "Observation selection" |
| StrategyRules.tsx:126 | Choice | "Same family as" |
| StrategyRules.tsx:142 | Choice | "Group operator" |
| EvidenceSmtMatrix.tsx:655 | Checklist toggle button | Institutional Checklist item |

## Static design references

These standalone Stitch exports are reference material outside both application entry points.

| Source | Control |
| --- | --- |
| design/stitch/ai-review-center/desktop.html:90 | select |
| design/stitch/ai-review-center/desktop.html:165 | textarea |
| design/stitch/ai-review-center/mobile.html:77 | select |
| design/stitch/catalog/desktop.html:205 | select |
| design/stitch/catalog/desktop.html:228 | input |
| design/stitch/catalog/desktop.html:236 | input |
| design/stitch/catalog/desktop.html:242 | input |
| design/stitch/catalog/mobile.html:80 | select |
| design/stitch/catalog/mobile.html:95 | input |
| design/stitch/data-library/desktop.html:82 | input |
| design/stitch/data-library/desktop.html:89 | input |
| design/stitch/data-library/desktop.html:96 | select |
| design/stitch/data-library/desktop.html:446 | select |
| design/stitch/data-library/desktop.html:457 | select |
| design/stitch/data-library/desktop.html:468 | input |
| design/stitch/data-library/desktop.html:503 | input |
| design/stitch/data-library/desktop.html:509 | select |
| design/stitch/data-library/desktop.html:521 | input |
| design/stitch/data-library/desktop.html:527 | input |
| design/stitch/data-library/desktop.html:558 | input |
| design/stitch/data-library/desktop.html:717 | select |
| design/stitch/data-library/mobile.html:201 | input |
| design/stitch/data-library/mobile.html:208 | input |
| design/stitch/data-library/mobile.html:215 | select |
| design/stitch/data-library/mobile.html:484 | select |
| design/stitch/data-library/mobile.html:496 | select |
| design/stitch/data-library/mobile.html:506 | input |
| design/stitch/data-library/mobile.html:532 | input |
| design/stitch/data-library/mobile.html:538 | select |
| design/stitch/data-library/mobile.html:553 | input |
| design/stitch/data-library/mobile.html:580 | input |
| design/stitch/data-library/mobile.html:676 | select |
| design/stitch/decision-review/desktop.html:704 | textarea |
| design/stitch/decision-review/desktop.html:720 | input |
| design/stitch/decision-review/desktop.html:724 | input |
| design/stitch/decision-review/desktop.html:728 | input |
| design/stitch/decision-review/desktop.html:835 | select |
| design/stitch/decision-review/desktop.html:847 | input |
| design/stitch/decision-review/desktop.html:858 | input |
| design/stitch/decision-review/mobile.html:359 | textarea |
| design/stitch/decision-review/mobile.html:371 | input |
| design/stitch/decision-review/mobile.html:379 | input |
| design/stitch/decision-review/mobile.html:387 | input |
| design/stitch/decision-review/mobile.html:468 | select |
| design/stitch/decision-review/mobile.html:479 | input |
| design/stitch/decision-review/mobile.html:485 | input |
| design/stitch/learning-journal/desktop.html:6 | input |
| design/stitch/learning-journal/desktop.html:128 | input |
| design/stitch/learning-journal/desktop.html:136 | input |
| design/stitch/learning-journal/desktop.html:144 | input |
| design/stitch/learning-journal/desktop.html:158 | textarea |
| design/stitch/learning-journal/desktop.html:189 | select |
| design/stitch/learning-journal/desktop.html:212 | input |
| design/stitch/learning-journal/desktop.html:217 | input |
| design/stitch/learning-journal/desktop.html:222 | textarea |
| design/stitch/learning-journal/desktop.html:244 | input |
| design/stitch/learning-journal/desktop.html:246 | select |
| design/stitch/learning-journal/mobile.html:146 | input |
| design/stitch/learning-journal/mobile.html:159 | input |
| design/stitch/learning-journal/mobile.html:169 | input |
| design/stitch/learning-journal/mobile.html:186 | textarea |
| design/stitch/learning-journal/mobile.html:205 | select |
| design/stitch/learning-journal/mobile.html:229 | input |
| design/stitch/learning-journal/mobile.html:234 | input |
| design/stitch/learning-journal/mobile.html:239 | textarea |
| design/stitch/learning-journal/mobile.html:264 | input |
| design/stitch/learning-journal/mobile.html:267 | select |
| design/stitch/overview/mobile.html:97 | select |
| design/stitch/overview/mobile.html:106 | select |
| design/stitch/plans/desktop.html:147 | input |
| design/stitch/plans/mobile.html:119 | input |
| design/stitch/plans/mobile.html:249 | custom |
| design/stitch/plans/mobile.html:278 | select |
| design/stitch/plans/mobile.html:438 | input |
| design/stitch/plans/mobile.html:442 | input |
| design/stitch/plans/mobile.html:446 | input |
| design/stitch/plans/mobile.html:450 | input |
| design/stitch/settings/desktop.html:57 | input |
| design/stitch/settings/desktop.html:64 | input |
| design/stitch/settings/desktop.html:71 | input |
| design/stitch/settings/desktop.html:78 | input |
| design/stitch/settings/desktop.html:115 | input |
| design/stitch/settings/desktop.html:129 | input |
| design/stitch/settings/desktop.html:143 | input |
| design/stitch/settings/desktop.html:157 | input |
| design/stitch/settings/desktop.html:179 | input |
| design/stitch/settings/mobile.html:172 | input |
| design/stitch/signals/desktop.html:38 | input |
| design/stitch/signals/desktop.html:45 | select |
| design/stitch/signals/desktop.html:69 | select |
| design/stitch/signals/desktop.html:83 | select |
| design/stitch/signals/desktop.html:98 | select |
| design/stitch/signals/desktop.html:113 | input |
| design/stitch/signals/desktop.html:115 | input |
| design/stitch/signals/mobile.html:64 | input |
| design/stitch/signals/mobile.html:71 | select |
| design/stitch/signals/mobile.html:100 | select |
| design/stitch/signals/mobile.html:111 | select |
| design/stitch/signals/mobile.html:436 | input |
| design/stitch/strategy-builder/desktop.html:5 | input |
| design/stitch/strategy-builder/desktop.html:57 | input |
| design/stitch/strategy-builder/desktop.html:299 | input |
| design/stitch/strategy-builder/desktop.html:304 | select |
| design/stitch/strategy-builder/desktop.html:313 | select |
| design/stitch/strategy-builder/desktop.html:322 | textarea |
| design/stitch/strategy-builder/desktop.html:707 | select |
| design/stitch/strategy-builder/desktop.html:713 | select |
| design/stitch/strategy-builder/mobile.html:63 | input |
| design/stitch/strategy-builder/mobile.html:182 | input |
| design/stitch/strategy-builder/mobile.html:187 | input |
| design/stitch/strategy-builder/mobile.html:193 | select |
| design/stitch/strategy-builder/mobile.html:206 | select |
| design/stitch/strategy-builder/mobile.html:217 | textarea |
| design/stitch/strategy-builder/mobile.html:418 | select |
| design/stitch/strategy-lab/desktop.html:4 | input |
| design/stitch/strategy-lab/desktop.html:72 | select |
| design/stitch/strategy-lab/desktop.html:92 | select |
| design/stitch/strategy-lab/desktop.html:291 | select |
| design/stitch/strategy-lab/desktop.html:300 | select |
| design/stitch/strategy-lab/desktop.html:309 | input |
| design/stitch/strategy-lab/desktop.html:314 | select |
| design/stitch/strategy-lab/desktop.html:326 | input |
| design/stitch/strategy-lab/desktop.html:333 | input |
| design/stitch/strategy-lab/desktop.html:352 | select |
| design/stitch/strategy-lab/desktop.html:526 | input |
| design/stitch/strategy-lab/desktop.html:531 | select |
| design/stitch/strategy-lab/desktop.html:540 | input |
| design/stitch/strategy-lab/desktop.html:545 | select |
| design/stitch/strategy-lab/desktop.html:555 | input |
| design/stitch/strategy-lab/desktop.html:559 | input |
| design/stitch/strategy-lab/mobile.html:55 | select |
| design/stitch/strategy-lab/mobile.html:196 | select |
| design/stitch/strategy-lab/mobile.html:207 | select |
| design/stitch/terminal/desktop.html:124 | input |

## Migration and verification

Both application entry points now use the same field components and tokens. The inventory includes 220 native declarations across 45 files. The standalone catalog contributed another three MUI text/date fields and two MUI select fields. The eight search fields keep their existing filtering handlers.

| Area | Verification |
| --- | --- |
| Source coverage | Native input, select and textarea JSX remains only in `frontend/src/FormControls.tsx`. |
| Responsive layout | Chromium checked 50 production screen and panel snapshots across 320px and 1440px. The checks measured field geometry and computed styles. |
| Indicator editors | Opened all 27 indicator editors at both widths. A regression test exercises the narrow CRT editor with long evidence labels. |
| Conditional forms | Browser fixtures exercised both planner outcome dialogs, the blind assessment and the follow-up drill at both widths. |
| Interaction | Checked empty and filled search, clear and refocus, hover, active, keyboard focus, disabled, validation feedback, error correction and reduced motion. The autofill check forced Chromium’s autofill pseudo-state. |
| Build and targeted tests | TypeScript and the production build passed. All 52 frontend unit tests and 10 focused browser tests passed. The two recorded-data tests and the statement-upgrade test passed. |
| Lint | The frontend has no configured lint script. Oxlint returned eight warnings and no errors. |
| Full browser suite | All 247 Playwright tests passed in a single unfiltered run with one worker, zero skips and zero retries (27.7 minutes). |
| Paper review | All eight phases passed across fresh application processes, including the pinned SMT confirmation and its subsequent invalidation. |

The static Stitch exports above preserve the supplied reference designs. The drawing toolbar’s snap checkbox remains visually hidden under its labeled magnet control, which supplies the visible focus and checked states. File selection, dates and colors retain the operating system’s picker dialogs.
