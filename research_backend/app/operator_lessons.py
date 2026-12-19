"""Public screen interactions, receipt interpretation and learner controls.

All examples run against declared facts only. No control handler, account, profile,
credentials or connection is opened by the teaching layer.
"""
from pathlib import PurePosixPath
import re

from .method_lessons import LESSONS,_lesson


def _words(value):
    return re.sub(r"(?<=[a-z])(?=[A-Z])"," ",value.replace("_"," ")).strip()


def _demo(unit, inputs, steps, yes, no, question, right, wrong, feedback):
    return dict(unit=unit,inputs=[dict(label=k,value=str(v)) for k,v in inputs],steps=steps,
                pass_text=yes,fail_text=no,check=question,correct=right,incorrect=wrong,explain=feedback)


def _build(record,title,summary,rule,demo,limits,*,aliases=(),horizon="Operations",timeframe="Per event"):
    live = "Read-only demonstration. Use the original screen for the current state and its saved evidence."
    key = record["id"]
    guide = LESSONS.get(key)
    if guide:
        demo.update(pass_text=guide["example"],fail_text=guide["near_miss"])
    else:
        guide = _lesson(title,list(aliases) or [_words(key.split(".")[-1])],record["market"],timeframe,
                        record["source"],summary=summary,rule=rule,example=demo["pass_text"],
                        near_miss=demo["fail_text"],limits=limits,live=live,horizon=horizon)
    return dict(guide,demo=demo)


def _control(row):
    s = row["settings"]
    trigger,action = s["trigger"],s["action"]
    screen = _words(s["component"])
    title = row["label"]
    if title in ("Control","Custom control") or not title:
        title = screen+" · "+_words(s["tag"])+" · "+trigger.lower()
    limits = s["limits"]
    context = [("Screen",screen),("Control",title)]
    contract = ", ".join(_words(k)+" "+str(v) for k,v in limits.items())
    if contract:
        context.append(("Declared bounds",contract))
    if s["choices"]:
        context.append(("Options",", ".join(s["choices"])))
    summary = f"“{title}” belongs to {screen}. {action}"
    rule = f"The {s['tag']} declaration uses {trigger.lower()}. {s['availability']}"
    if contract:
        rule+=" Declared input constraints include "+contract+"."
    if s["choices"]:
        rule+=" The listed options are "+", ".join(s["choices"])+"."
    if trigger=="Disclosure":
        actual = "The details for “"+title+"” become visible. Closing the disclosure hides the same information."
        near = "Reading the disclosure does not submit a change or refresh old evidence."
        question,right,wrong = "What changes when the details are expanded?","Visibility","Saved settings"
    elif s["choices"]:
        actual = "The declared list includes "+s["choices"][0]+". Select that value in the example."
        near = "An unlisted value cannot be selected from these options."
        question = "A learner needs a value missing from the list. What can they conclude?"
        right,wrong = "This list offers no matching choice","Choosing the nearest label sets the missing value"
    elif "min" in limits or "max" in limits:
        k = "min" if "min" in limits else "max"
        side = "below" if k=="min" else "above"
        actual = f"The declared {k} bound is {limits[k]}. Equality satisfies this single bound."
        near = f"A value {side} {limits[k]} violates that bound. The field may still allow typing it."
        question,right,wrong = "Which value satisfies this one bound?","The boundary itself","A value "+side+" the boundary"
    elif trigger=="Follow link":
        actual = f"The example follows the “{title}” link from {screen}. Check the destination or completed download."
        near = "A link click is insufficient evidence that a file opened or a download completed."
        question,right,wrong = "What confirms the result?","The intended destination or file","A pointer click"
    elif trigger in ("Edit","Change","Select"):
        actual = f"In {screen}, the chosen input generates a {trigger.lower()} event for “{title}”."
        near = "Focusing the input and leaving its value untouched does not establish a change."
        question = "Which action changes the input before any separate save step?"
        right,wrong = "Replace the current value with a different valid value","Focus the field and move away"
    else:
        actual = f"With “{title}” available, follow its {trigger.lower()} interaction in {screen}. Check the next screen state."
        near = "An unavailable action, or a missing confirmation, leaves the result unverified."
        question,right,wrong = "What would establish the outcome?","A matching result on the correct screen","The label alone"
    demo = _demo("control state",context,[f"Find {title} in {screen}.",rule,action],actual,near,
                 question,right,wrong,actual+" "+near)
    return _build(row,title,summary,rule,demo,"Availability can depend on the selected item and account. "
                  "This lesson cannot submit the control. A displayed label alone cannot confirm a saved result.",
                  aliases=[screen,trigger])


def _receipt(row):
    from .reason_lessons import evidence
    facts = evidence(row)
    key = row["id"]
    source = _words(PurePosixPath(row["source"]).stem)
    title = row["label"]
    yes,no = facts["example"],facts["near_miss"]
    demo = _demo("decision record",[("Producer",source),("Record",title)],
                 [facts["meaning"],facts["rule"],"Match the observation to the original decision and cutoff."],
                 yes,no,"Which example fits “"+title+"” in "+source+"?",yes,no,facts["rule"])
    return _build(row,title,facts["meaning"],facts["rule"],demo,
                  "One condition cannot establish a fill. Check the original inputs, timestamp and implementation.",
                  aliases=[source,key.split(".")[-1].upper()])


def _navigation(row):
    key = row["id"]
    family = key.split(".")[0]
    title,s = row["label"],row.get("settings",{})
    if family=="coach":
        from .coach_lessons import COURSE
        skill = COURSE[key.split(".")[-1]]
        case,second = skill.cases
        demo = _demo("practice",[("Observation",case.evidence)],
                     [skill.objective,case.evidence,case.feedback],
                     case.choices[case.answer]+". "+case.feedback,
                     second.evidence+" "+second.feedback,case.evidence,
                     case.choices[case.answer],case.choices[1-case.answer],case.feedback)
        return _build(row,title,skill.objective,case.feedback,demo,
                      "This synthetic exercise checks one decision. The live session can have different inputs.",
                      aliases=[key.split(".")[-1]],horizon="Practice")
    advice = s.get("objective") or s.get("hint") or row.get("glossary",{}).get("meaning")
    if not advice:
        advice = f"Locate {title} in the {_words(PurePosixPath(row['source']).stem)} view. Confirm the active workspace before using its tools."
    intro = f"{title} · {row['market']}"
    example = f"Follow the {title} entry to its own view. Verify its title and original selection before continuing."
    miss = "A similarly named view on a different instrument cannot establish the state of this selection."
    demo = _demo("screen",[("View",title),("Scope",row["market"])],[intro,advice,"Check which view and item are active."],
                 example,miss,"The same view opens for another instrument. What needs checking?",
                 "The active workspace and original selection","Only the matching view title",miss)
    return _build(row,title,advice,advice,demo,"Opening a lesson leaves the original workspace unchanged.",
                  aliases=[family,key.split(".")[-1]])


def lesson(row):
    family = row["id"].partition(".")[0]
    if family=="control":
        return _control(row)
    if family in ("outcome","guard","alert"):
        return _receipt(row)
    if family in ("workspace","terminal","coach","prompt","drill"):
        return _navigation(row)
    guide = LESSONS.get(row["id"])
    if not guide:
        return None
    demo = _demo("evidence",[("Topic",guide["title"])],[guide["summary"],guide["rule"],guide["limits"]],
                 guide["example"],guide["near_miss"],"Which case illustrates the rule?",
                 guide["example"],guide["near_miss"],guide["rule"])
    return dict(guide,demo=demo)
