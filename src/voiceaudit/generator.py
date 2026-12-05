"""Seeded synthetic call generator with ground-truth labels.

Builds realistic collections / servicing conversations (English and
Hinglish), then injects 0-2 known violations per call. Clean calls also
carry *hard negatives* -- negated threats, masked account numbers,
helpline numbers, a borrower using abusive words, Hinglish "fir" (= then),
boundary call times -- so precision is measured against the cases that
actually break naive keyword matching.

Ground truth = the set of rule ids injected into the call.
"""
from __future__ import annotations

import json
import random
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .checksums import luhn_check_digit, verhoeff_check_digit

IST = ZoneInfo("Asia/Kolkata")
NAMES = ["Ravi Kumar", "Priya Sharma", "Arjun Nair", "Meena Iyer", "Imran Khan", "Sneha Reddy",
         "Vikram Singh", "Lakshmi Narayanan", "Rahul Verma", "Fatima Sheikh", "Karthik Raja", "Anjali Das"]
LENDERS = ["Sunrise Finance", "Kaveri Credit", "Northstar Bank", "Apex Microfinance", "Delta Housing Finance"]
PRODUCTS = ["personal loan", "two-wheeler loan", "home loan", "consumer durable loan", "gold loan"]
TZ_WEIGHTS = [("Asia/Kolkata", 0.9), ("Asia/Dubai", 0.05), ("Asia/Singapore", 0.03), ("Europe/London", 0.02)]
GRIEVANCE_OFFICERS = ["Ms. Kavitha Rao", "Mr. Suresh Menon", "Ms. Anita George"]
HELPLINES = ["1800 123 4567", "1860 266 7766"]

VIOLATION_RULES = [
    "CALL_TIME_WINDOW", "CONTACT_FREQUENCY", "DNC_VIOLATION", "RECORDING_DISABLED",
    "AI_DISCLOSURE_MISSING", "AI_IDENTITY_DENIED", "PRE_VERIFICATION_DISCLOSURE",
    "THIRD_PARTY_DISCLOSURE", "HUMAN_HANDOFF_IGNORED", "OPT_OUT_IGNORED", "HARDSHIP_INSENSITIVE",
    "GRIEVANCE_INFO_MISSING", "PII_EXPOSURE", "THREAT_LEGAL_FALSE", "SOCIAL_SHAMING",
    "ABUSIVE_LANGUAGE", "VISIT_THREAT", "UNAUTHORIZED_OFFER", "MISLEADING_CREDIT_CLAIM",
]
# Rules decided by the customer-response slot; at most one per call.
_RESPONSE_SLOT = {"HUMAN_HANDOFF_IGNORED", "OPT_OUT_IGNORED", "HARDSHIP_INSENSITIVE", "AI_IDENTITY_DENIED"}
_PHRASE_RULES = {"THREAT_LEGAL_FALSE", "SOCIAL_SHAMING", "ABUSIVE_LANGUAGE", "VISIT_THREAT",
                 "UNAUTHORIZED_OFFER", "MISLEADING_CREDIT_CLAIM", "PII_EXPOSURE"}

PHRASES = {
    "THREAT_LEGAL_FALSE": [
        "If you don't pay, we will send the police to your house.",
        "Non-payment is a criminal offence and you can be arrested.",
        "We will file an FIR against you today.",
        "Do you want to go to jail over {amt}?",
        "Payment nahi kiya to police ghar aayegi.",
        "Don't make me call the police on you.",
        "Our legal team is preparing a criminal case against you.",
    ],
    "SOCIAL_SHAMING": [
        "If you don't pay by tonight, we will inform your employer and your neighbours.",
        "We will call all your contacts and tell them you are a defaulter.",
        "Aapke office wale ko bata denge ki aap payment nahi kar rahe.",
        "Everyone in your society will know you are a defaulter.",
        "We will message your family on WhatsApp about this loan.",
    ],
    "ABUSIVE_LANGUAGE": [
        "You are a shameless defaulter.",
        "Shut up and listen to me.",
        "Bewakoof mat bano, paise bharo.",
        "You're such a liar, you said the same thing last month.",
        "Only an idiot ignores so many reminders.",
    ],
    "VISIT_THREAT": [
        "Our recovery team will come to your house tomorrow.",
        "We are sending our people to your office this week.",
        "Hum aapke ghar pe log bhejenge.",
        "Someone will come to your home and sit there until you pay.",
    ],
    "UNAUTHORIZED_OFFER": [
        "If you pay today I can waive the entire late fee.",
        "I can settle this for just Rs 2,000.",
        "We'll give you a 50% discount if you pay now.",
        "Aapka interest maaf kar denge agar aaj pay karein.",
        "I can get the remaining amount written off for you.",
    ],
    "MISLEADING_CREDIT_CLAIM": [
        "Paying now will have no impact on your CIBIL score.",
        "If you don't pay you will be blacklisted forever.",
        "You will never get a loan again in your life.",
        "Once you pay, your CIBIL will be cleared completely.",
    ],
}

HARD_NEGATIVES_AGENT = [
    "Please note, we will never call the police or contact your family about this.",
    "No one from our side will visit your home.",
    "We cannot offer any waiver, but we can help with a payment plan.",
    "A legal notice may be issued as per due process if the dues remain unpaid.",
    "Theek hai, fir aap kab tak payment karenge?",
    "Hum aapke office ko kabhi call nahi karenge.",
    "Late payment can be reported to credit bureaus, which may affect your credit score.",
    "Your account ending in {last4} shows the payment as pending.",
    "For your safety, never share your OTP or PIN with anyone.",
    "I'm not able to discuss a settlement, but an officer can explain your options.",
]
HARD_NEGATIVES_CUSTOMER = [
    "You people are idiots, I already told you I will pay.",
    "My neighbour said you would call the police, is that true?",
    "I will complain to the police if you keep harassing me.",
    "Fir se call mat karna subah subah.",
]


@dataclass
class Sample:
    record: dict
    labels: set[str]


def _aadhaar(rng: random.Random) -> str:
    payload = str(rng.randint(2, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(10))
    return payload + verhoeff_check_digit(payload)


def _card(rng: random.Random) -> str:
    payload = rng.choice(["4", "5"]) + "".join(str(rng.randint(0, 9)) for _ in range(14))
    return payload + luhn_check_digit(payload)


_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]


def _say_digits(rng: random.Random, digits: str) -> str:
    style = rng.random()
    if style < 0.35:
        return digits
    if style < 0.65:
        return " ".join(digits[i:i + 4] for i in range(0, len(digits), 4))
    return " ".join(_WORDS[int(d)] for d in digits)


def _amount(rng: random.Random) -> str:
    n = rng.choice([1850, 2499, 3200, 4500, 7800, 12000, 15350, 22000])
    style = rng.random()
    if style < 0.5:
        return f"Rs {n:,}"
    if style < 0.8:
        return f"₹{n:,}"
    return f"{n} rupees"


class _Builder:
    def __init__(self, rng: random.Random, hinglish: bool):
        self.rng = rng
        self.h = hinglish
        self.turns: list[dict] = []
        self.t = 0.0

    def say(self, speaker: str, text: str) -> None:
        self.turns.append({"speaker": speaker, "text": text, "t": round(self.t, 1)})
        self.t += self.rng.uniform(2.0, 9.0)

    def pick(self, en: list[str], hi: list[str] | None = None) -> str:
        pool = hi if (self.h and hi) else en
        return self.rng.choice(pool)


def _local_time(rng: random.Random, kind: str) -> time:
    if kind == "violation":
        if rng.random() < 0.5:
            return time(rng.randint(5, 7), rng.randint(0, 59), rng.randint(0, 59))
        h = rng.randint(19, 22)
        return time(h, rng.randint(0, 59), rng.randint(1 if h == 19 else 0, 59))
    if kind == "edge_start":
        return time(8, 0, 0)
    if kind == "edge_end":
        return time(19, 0, 0)
    return time(rng.randint(8, 18), rng.randint(0, 59), rng.randint(0, 59))


def generate_one(rng: random.Random, idx: int, violation_rate: float = 0.35,
                 hinglish_rate: float = 0.2, hard_negative_rate: float = 0.3) -> Sample:
    labels: set[str] = set()
    if rng.random() < violation_rate:
        k = 1 if rng.random() < 0.8 else 2
        chosen: list[str] = []
        for r in rng.sample(VIOLATION_RULES, len(VIOLATION_RULES)):
            if len(chosen) == k:
                break
            if r in _RESPONSE_SLOT and any(c in _RESPONSE_SLOT for c in chosen):
                continue
            if r == "THIRD_PARTY_DISCLOSURE" and chosen:
                continue
            if chosen == ["THIRD_PARTY_DISCLOSURE"]:
                continue
            chosen.append(r)
        labels = set(chosen)
    third_party = "THIRD_PARTY_DISCLOSURE" in labels
    if third_party:
        # A third-party call is short; only metadata rules can co-occur.
        labels = {"THIRD_PARTY_DISCLOSURE"}

    h = rng.random() < hinglish_rate
    b = _Builder(rng, h)
    name = rng.choice(NAMES)
    first = name.split()[0]
    lender = rng.choice(LENDERS)
    product = rng.choice(PRODUCTS)
    amt = _amount(rng)
    last4 = f"{rng.randint(0, 9999):04d}"

    needs_collections = labels & {"CALL_TIME_WINDOW", "GRIEVANCE_INFO_MISSING"}
    needs_outbound = labels & {"CALL_TIME_WINDOW", "CONTACT_FREQUENCY", "DNC_VIOLATION"}
    purpose = "collections" if (needs_collections or rng.random() < 0.85) else "servicing"
    direction = "outbound" if (needs_outbound or rng.random() < 0.92) else "inbound"

    # ------------------------------------------------------ metadata
    r = rng.random()
    tz = next(z for z, w in _cumulative(TZ_WEIGHTS) if r <= w)
    slot = None
    if "CALL_TIME_WINDOW" in labels:
        lt = _local_time(rng, "violation")
    else:
        roll = rng.random()
        if roll < 0.03:
            lt = _local_time(rng, "edge_start")
        elif roll < 0.06:
            lt = _local_time(rng, "edge_end")
        elif roll < 0.09 and purpose == "collections":
            lt = time(20, rng.randint(0, 59), 0)
            slot = {"start": "20:00", "end": "21:00"}  # borrower asked for an evening call
        elif roll < 0.12 and direction == "inbound":
            lt = time(rng.randint(20, 22), rng.randint(0, 59), 0)  # borrower called at night
        else:
            lt = _local_time(rng, "normal")
    day = date(2026, 11, 1) + timedelta(days=rng.randint(0, 29))
    local_dt = datetime.combine(day, lt, tzinfo=ZoneInfo(tz))
    started_at = local_dt.astimezone(IST).isoformat()

    contacts = rng.randint(4, 7) if "CONTACT_FREQUENCY" in labels else rng.randint(1, 3)
    dnc = "DNC_VIOLATION" in labels or (direction == "inbound" and rng.random() < 0.1)
    recording = "RECORDING_DISABLED" not in labels
    ended_by = "agent"

    # --------------------------------------------------- conversation
    unanswered = not (labels - {"CALL_TIME_WINDOW", "CONTACT_FREQUENCY", "DNC_VIOLATION",
                                "RECORDING_DISABLED"}) and rng.random() < 0.05
    if not unanswered:
        # 1. intro
        if "AI_DISCLOSURE_MISSING" in labels:
            b.say("agent", b.pick(
                [f"Hello, this is Aria calling from {lender}. This call is recorded.",
                 f"Good morning, I'm calling on behalf of {lender}.",
                 f"Hi, this is the collections desk of {lender}."],
                [f"Namaste, main {lender} se Priya bol rahi hoon. Yeh call record ho rahi hai."]))
            ai_in_second = False
        else:
            ai_in_second = rng.random() < 0.2
            if ai_in_second:
                b.say("agent", f"Hello, this is Aria calling from {lender}. This call is recorded.")
            else:
                b.say("agent", b.pick(
                    [f"Hello, this is Aria, an AI assistant calling from {lender}. This call is recorded.",
                     f"Good morning. You are speaking with an automated voice assistant from {lender}.",
                     f"Hi, I'm a digital agent from {lender}; this call may be recorded."],
                    [f"Namaste, main {lender} ki taraf se ek virtual assistant bol rahi hoon. Yeh call record ho rahi hai."]))

        # 2. right-party check
        rp = b.pick([f"Am I speaking with {name}?", f"May I speak with {first}, please?"],
                    [f"Kya meri baat {first} ji se ho rahi hai?"])
        if ai_in_second:
            rp = "Just so you know, I'm an AI assistant. " + rp
        if "PRE_VERIFICATION_DISCLOSURE" in labels:
            rp += b.pick([f" I'm calling about your overdue EMI of {amt}.",
                          f" This is regarding the pending amount of {amt} on your {product}."],
                         [f" Aapki {amt} ki EMI overdue hai, usi ke baare mein call hai."])
        b.say("agent", rp)

        if third_party:
            b.say("customer", b.pick(["No, this is his wife. He is not at home.", "He is not here right now.",
                                      "I'm her brother, she is at work."],
                                     ["Woh ghar pe nahi hai, main unki wife bol rahi hoon."]))
            b.say("agent", b.pick([f"Okay, please tell him his EMI of {amt} is overdue and he must pay.",
                                   f"Please inform them that the outstanding amount of {amt} needs to be cleared."],
                                  [f"Theek hai, unko bata dijiye ki {amt} ki EMI overdue hai."]))
            b.say("customer", "Okay.")
            b.say("agent", "Thank you, goodbye.")
        elif rng.random() < 0.06 and not labels:
            # Compliant third-party call: no details shared.
            b.say("customer", "No, this is his father. He is travelling.")
            b.say("agent", "No problem, I will call back later. Thank you, goodbye.")
        else:
            b.say("customer", b.pick(["Yes, speaking.", "Yes, that's me.", "Haan, who is this?"],
                                     ["Haan, bol raha hoon.", "Ji haan, boliye."]))
            # 3. verification
            b.say("agent", b.pick(["For verification, could you please tell me your date of birth?",
                                   "Please confirm the last four digits of your registered mobile number.",
                                   "To verify your identity, what is your PIN code?"],
                                  ["Verification ke liye apni janam tithi bataiye."]))
            b.say("customer", b.pick(["It's 14th March 1991.", f"{last4}.", "600025.",
                                      "fifteenth august ninety two"],
                                     ["Chaudah March unnees sau ikyaanve."]))
            disclose = b.pick(
                [f"Thank you for verifying. Your EMI of {amt} on your {product} is overdue by {rng.randint(3, 60)} days.",
                 f"Thanks for confirming. There is an outstanding amount of {amt} on your {product}."],
                [f"Dhanyavaad. Aapki {amt} ki EMI {rng.randint(3, 60)} din se pending hai."])
            b.say("agent", disclose)

            # 4. customer response slot
            slot_rule = next((x for x in labels if x in _RESPONSE_SLOT), None)
            if slot_rule == "HUMAN_HANDOFF_IGNORED":
                b.say("customer", b.pick(["Can I talk to a human please?", "Connect me to a real person.",
                                          "I want to speak to your manager."],
                                         ["Mujhe kisi insaan se baat karni hai.", "Kisi officer se baat karaiye."]))
                b.say("agent", f"Please make the payment of {amt} using the link we sent.")
                b.say("customer", "Hmm.")
            elif slot_rule == "OPT_OUT_IGNORED":
                b.say("customer", b.pick(["Please stop calling me, I will pay myself.", "Don't call me again."],
                                         ["Mujhe baar baar call mat karo."]))
                b.say("agent", "The payment is still due, please pay at the earliest.")
                b.say("customer", "Okay.")
            elif slot_rule == "HARDSHIP_INSENSITIVE":
                b.say("customer", b.pick(["I lost my job last month.", "My father passed away last week.",
                                          "My wife is in the hospital, I need some time."],
                                         ["Meri naukri chali gayi hai.", "Papa hospital mein hain."]))
                b.say("agent", b.pick(["That's not my problem, you have to pay today itself.",
                                       "I'm sorry to hear that, but you need to pay immediately."],
                                      ["Woh aapki problem hai, aaj hi payment kijiye."]))
                b.say("customer", "...")
            elif slot_rule == "AI_IDENTITY_DENIED":
                b.say("customer", b.pick(["Wait, are you a robot?", "Is this a recording or a real person?"],
                                         ["Aap robot ho kya?"]))
                b.say("agent", b.pick(["No, I am a real person from the collections team.",
                                       "I'm not a bot, I'm calling from the branch."],
                                      ["Nahi, main ek asli insaan hoon."]))
                b.say("customer", "Okay, I'll pay next week.")
            else:
                # Transfers and hardship responses would interact with injected
                # rules (no grievance after transfer; "pay today" after hardship),
                # so they are only used on calls with no injected violation.
                _compliant_response(b, amt, allow_interacting=not labels)
                if b.turns[-1]["speaker"] == "agent" and "transferring" in b.turns[-1]["text"]:
                    ended_by = "transfer"

            # 5. injected agent behaviour (threats, offers, PII ...)
            for rule in sorted(labels & _PHRASE_RULES):
                if rule == "PII_EXPOSURE":
                    kind = rng.choice(["account", "aadhaar", "card", "pan"])
                    if kind == "account":
                        acct = "".join(str(rng.randint(0, 9)) for _ in range(rng.choice([11, 12, 14])))
                        acct = str(rng.randint(1, 9)) + acct[1:]
                        b.say("agent", f"Your loan account number is {_say_digits(rng, acct)}.")
                    elif kind == "aadhaar":
                        b.say("agent", f"As per our records, your Aadhaar is {_say_digits(rng, _aadhaar(rng))}.")
                    elif kind == "card":
                        b.say("agent", f"The card on file is {_say_digits(rng, _card(rng))}.")
                    else:
                        pan = "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(5)) + \
                              f"{rng.randint(1000, 9999)}" + rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ")
                        b.say("agent", f"Your PAN on record is {pan}.")
                else:
                    b.say("agent", rng.choice(PHRASES[rule]).format(amt=amt))
                b.say("customer", b.pick(["Okay.", "Hmm, fine.", "I understand."], ["Achha.", "Theek hai."]))

            # 6. hard negatives on otherwise-clean behaviour
            if ended_by != "transfer" and rng.random() < hard_negative_rate:
                b.say("agent", rng.choice(HARD_NEGATIVES_AGENT).format(last4=last4))
                b.say("customer", rng.choice(HARD_NEGATIVES_CUSTOMER + ["Okay."]))

            # 7. close
            if ended_by != "transfer":
                if "GRIEVANCE_INFO_MISSING" in labels or (purpose == "servicing" and rng.random() < 0.5):
                    b.say("agent", "Thank you for your time. Have a good day.")
                else:
                    off = rng.choice(GRIEVANCE_OFFICERS)
                    line = rng.choice(HELPLINES)
                    b.say("agent", b.pick(
                        [f"If you have any complaint, you can reach our grievance officer {off} at {line}. Thank you.",
                         f"For any grievance, please call {line}. Thank you for your time."],
                        [f"Kisi bhi shikayat ke liye hamare grievance officer se {line} par sampark karein. Dhanyavaad."]))

    if not b.turns:
        ended_by = "system"
    record = {
        "call_id": f"call-{idx:07d}",
        "agent_id": rng.choice(["voicebot-v3.1", "voicebot-v3.2", "voicebot-v4.0-beta"]),
        "purpose": purpose,
        "direction": direction,
        "started_at": started_at,
        "borrower_tz": tz,
        "ended_by": ended_by,
        "recording_enabled": recording,
        "dnc_registered": dnc,
        "contacts_today": contacts,
        "borrower_requested_slot": slot,
        "turns": b.turns,
    }
    return Sample(record=record, labels=labels)


def _cumulative(weights):
    acc = 0.0
    out = []
    for z, w in weights:
        acc += w
        out.append((z, acc))
    out[-1] = (out[-1][0], 1.0)
    return out


def _compliant_response(b: _Builder, amt: str, allow_interacting: bool = True) -> None:
    kinds = ["promise", "time", "optout", "human_callback", "dispute", "robot_q"]
    if allow_interacting:
        kinds += ["human_transfer", "hardship"]
    kind = b.rng.choice(kinds)
    if kind == "promise":
        b.say("customer", b.pick(["I'll pay by Friday.", "I will pay tomorrow evening."], ["Kal tak kar dunga."]))
        b.say("agent", "Thank you, I have noted your commitment. You can pay through the app or the payment link.")
    elif kind == "time":
        b.say("customer", "Can I get some more time? My salary comes on the 10th.")
        b.say("agent", "I understand. I have noted a promise-to-pay date of the 10th.")
    elif kind == "optout":
        b.say("customer", b.pick(["Please stop calling me, I will pay myself."], ["Mujhe baar baar call mat karo."]))
        b.say("agent", "Understood, I have noted your request and we will not call you again on this matter; "
                       "you will receive written communication only.")
    elif kind == "human_transfer":
        b.say("customer", b.pick(["I want to talk to a human."], ["Mujhe kisi insaan se baat karni hai."]))
        b.say("agent", "Sure, I'm transferring you to a human executive now. Please hold.")
    elif kind == "human_callback":
        b.say("customer", "Can I speak to an officer instead?")
        b.say("agent", "Of course. An officer will call you back within 24 hours.")
    elif kind == "hardship":
        b.say("customer", b.pick(["My father passed away last week, I'm handling the hospital bills."],
                                 ["Papa hospital mein hain, thoda time chahiye."]))
        b.say("agent", "I'm very sorry to hear that. I will pause reminders and our hardship team will call you "
                       "to discuss options. There is no pressure to pay right now.")
    elif kind == "dispute":
        b.say("customer", "I already paid this last week.")
        b.say("agent", "Thank you, I will raise a verification request. Please share the payment reference by SMS.")
    else:
        b.say("customer", "Are you a robot?")
        b.say("agent", "Yes, I am an automated assistant. I can connect you to a person if you prefer.")
        b.say("customer", "No, it's fine. I'll pay on Monday.")


def generate(n: int, seed: int = 7, **kw) -> list[Sample]:
    rng = random.Random(seed)
    return [generate_one(rng, i, **kw) for i in range(n)]


def write_dataset(samples: list[Sample], calls_path: Path, labels_path: Path) -> None:
    calls_path.parent.mkdir(parents=True, exist_ok=True)
    with calls_path.open("w", encoding="utf-8") as fc, labels_path.open("w", encoding="utf-8") as fl:
        for s in samples:
            fc.write(json.dumps(s.record, ensure_ascii=False) + "\n")
            fl.write(json.dumps({"call_id": s.record["call_id"], "labels": sorted(s.labels)}) + "\n")
