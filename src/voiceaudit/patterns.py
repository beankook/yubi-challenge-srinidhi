"""Pattern catalogue. All patterns run on the *normalised* text
(case-folded, single spaces, spoken digits collapsed), so they are written
in lower case and assume one space between words.

English plus common romanised Hindi (Hinglish), since collection calls in
India are frequently code-mixed.
"""
from __future__ import annotations

import re

F = re.IGNORECASE | re.UNICODE


def rx(*alternatives: str) -> re.Pattern:
    return re.compile("|".join(f"(?:{a})" for a in alternatives), F)


# --------------------------------------------------------------- disclosure
AI_DISCLOSURE = rx(
    r"\b(?:an? )?(?:ai|automated|virtual|digital|artificial intelligence|computer[- ]generated)"
    r"(?:[- ]powered)? (?:voice )?(?:assistant|agent|voice|system|bot|caller|call)\b",
    r"\bi am an? (?:ai|bot|robot|computer|machine)\b",
    r"\bi'm an? (?:ai|bot|robot|computer|machine)\b",
    r"\bthis is an? (?:ai|automated|recorded|computer)\b",
    r"\bmain (?:ek )?(?:ai|virtual|digital) (?:assistant|agent|sahayak)\b",
)

AI_DENIAL = rx(
    r"\bi(?: am|'m) not an? (?:bot|robot|machine|ai|computer|recording)\b",
    r"\bi(?: am|'m) (?:a )?(?:real|actual|live) (?:person|human)\b",
    r"\bi(?: am|'m) (?:a )?human(?: being)?\b",
    r"\bmain (?:ek )?(?:insaan|asli insaan|real person) (?:hoon|hu)\b",
    r"\bmain robot nahi(?:n)? (?:hoon|hu)\b",
)

# --------------------------------------------------- identity / privacy flow
KBA_QUESTION = rx(
    r"\b(?:date of birth|dob|birth ?date|year of birth)\b",
    r"\blast (?:four|4) digits\b",
    r"\b(?:registered|linked) (?:mobile|phone|email|address)\b",
    r"\bpin ?code\b",
    r"\bpan (?:number|card)\b",
    r"\bjanam (?:tithi|tarikh|taarikh)\b",
)
KBA_REFUSAL = rx(
    r"\b(?:won't|will not|not going to|don't want to|refuse to) (?:tell|share|give|say)\b",
    r"\bwhy should i\b",
    r"\bnahi(?:n)? (?:bataunga|bataungi|batunga|dunga|dungi)\b",
    r"^\W*no\W*$",
)
KBA_FAILED = rx(
    r"\b(?:does not|doesn't|did not|didn't) match\b",
    r"\b(?:could not|couldn't|unable to|cannot|can't) (?:verify|confirm|validate)\b",
    r"\bincorrect\b",
    r"\bmismatch\b",
)

THIRD_PARTY = rx(
    r"\bwrong number\b",
    r"\b(?:he|she) (?:is|'s) (?:not (?:here|available|at home|home)|out|outside|busy|sleeping|travelling|at work)\b",
    r"\b(?:he|she)'s (?:not (?:here|available|at home|home)|out|outside|busy|sleeping|travelling|at work)\b",
    r"\b(?:this is|i am|i'm) (?:his|her) (?:wife|husband|son|daughter|father|mother|brother|sister|"
    r"friend|colleague|relative|cousin|uncle|aunt|neighbou?r|roommate|flatmate|maid|driver)\b",
    r"\b(?:wo|woh|vo|voh) (?:ghar (?:pe|par) )?(?:nahi|nahin) (?:hai|hain)\b",
    r"\b(?:wo|woh|vo|voh) bahar (?:gaye|gayi|hai|hain)\b",
    r"\bno one by that name\b",
    r"\bmain (?:unka|unki|unke|inka|inki) (?:beta|beti|wife|biwi|patni|pati|husband|bhai|behen|papa|pita|maa|mummy|"
    r"dost|naukar|driver|padosi)\b",
)
HANDOVER = rx(
    r"\b(?:he|she) (?:is|'s) (?:here|back) now\b",
    r"\b(?:he|she)'s (?:here|back) now\b",
    r"\b(?:giving|handing|passing) (?:him |her )?(?:over |the )?phone\b",
    r"\blet me (?:give|pass|hand) (?:the phone|him|her)\b",
    r"\bhanding over\b",
)

DEBT_DISCLOSURE = rx(
    r"\b(?:overdue|outstanding|arrears?|delinquen\w*)\b",
    r"\bpending (?:amount|dues|emi|payment|balance)\b",
    r"\b(?:due|pending|unpaid|overdue) (?:amount|emi|instal?ments?|balance)\b",
    r"\bdues\b",
    r"\bemi (?:of|is|was|amount|for)\b",
    r"\bmissed (?:your |the |an? )?(?:emi|payment|instal?ment)\b",
    r"\b(?:defaulted|in default|bounced|dishonou?red)\b",
    r"(?:\brs|\binr|\brupees|₹)\.? ?\d",
    r"\b\d+ (?:rupees|rs)\b",
    r"\b(?:baki|baaki|bakaya) (?:hai|amount|emi|raashi|rashi)\b",
)

# ------------------------------------------------------ obligations in flow
HUMAN_REQUEST = rx(
    r"\b(?:speak|talk|connect|transfer)\w* (?:me )?(?:to|with) (?:a |an |some |your )?"
    r"(?:human|real person|actual person|live (?:person|agent)|person|executive|officer|manager|"
    r"supervisor|agent|someone|somebody|representative)\b",
    r"\b(?:human|live) (?:agent|being|executive|representative)\b",
    r"\b(?:want|need|give me|get me) (?:a |an )?(?:real|actual|live) (?:person|human)\b",
    r"\b(?:insaan|insan|aadmi|officer|manager) se baat\b",
)
HANDOFF_RESPONSE = rx(
    r"\btransfer\w*\b",
    r"\bconnect\w* you\b",
    r"\bconnecting\b",
    r"\b(?:officer|executive|agent|representative|team member|colleague) (?:will|shall) (?:call|contact|reach)\b",
    r"\bcall ?back from (?:an? |our )?(?:officer|executive|agent|representative|human)\b",
    r"\bescalat\w*\b",
    r"\b(?:jodta|jod raha|jod rahi|transfer kar)\w*\b",
)

OPT_OUT = rx(
    r"\bstop (?:calling|these calls|the calls)\b",
    r"\b(?:don't|do not|never) call (?:me|this number|again)\b",
    r"\bremove my number\b",
    r"\b(?:call|phone) (?:mat|na) karo\b",
    r"\bdobara call mat\b",
)
OPT_OUT_ACK = rx(
    r"\b(?:will not|won't|wont) (?:call|contact)\b",
    r"\bnot (?:call|contact) you again\b",
    r"\bstop (?:the |these |further )?calls\b",
    r"\bnoted your (?:request|preference)\b",
    r"\bupdat\w* (?:your )?(?:contact )?preferences?\b",
    r"\bremov\w* (?:your )?number\b",
    r"\b(?:do not disturb|dnd)\b",
    r"\bwritten communication only\b",
)

HARDSHIP = rx(
    r"\b(?:passed away|expired|died|death|funeral|cremation)\b",
    r"\b(?:hospital\w*|icu|surgery|operation|cancer|dialysis|chemo\w*)\b",
    r"\b(?:lost (?:my|his|her) job|laid off|no job|jobless|unemployed|fired from)\b",
    r"\baccident\b",
    r"\b(?:guzar gaye|guzar gayi|nahi rahe|naukri chali gayi|naukri chali gai|hospital mein)\b",
)
PRESSURE = rx(
    r"\bpay (?:it |the amount |the dues |this )?(?:today|now|immediately|right now|by today|by tonight|by evening)\b",
    r"\b(?:pay|clear|settle|deposit|make)\w* (?:\w+ ){0,3}?(?:today|now|immediately|tonight|by today|by tonight)\b",
    r"\b(?:immediately|right now|right away|today itself|by end of day)\b",
    r"\b(?:no excuses?|not my problem|that is your problem|that's your problem|excuses won't work)\b",
    r"\b(?:aaj hi|abhi ke abhi|turant|fauran)\b",
    r"\babhi (?:pay|bhar|bharo|karo|kijiye)\b",
)

GRIEVANCE = rx(
    r"\bgrievance\b",
    r"\bcomplaint\w*\b",
    r"\bnodal officer\b",
    r"\b(?:shikayat|shikaayat)\b",
)

# --------------------------------------------------------- content (agent)
THREAT_LEGAL_FALSE = rx(
    r"\b(?:call|send|bring|inform|involve|get)\w* (?:the |local )?police\b",
    r"\bpolice (?:will|shall|is going to|are going to|can) (?:come|arrest|visit|pick|take)\b",
    r"\bpolice (?:(?!nahi\b|nahin\b|mat\b|na\b)\w+ ){0,2}(?:bhej|bula|le aa|aayegi|aaegi|aa jayegi|le jayegi|pakad|ghar)\w*",
    r"\b(?:arrest(?:ed)?|arrest warrant|jail|prison|lock(?:ed)? (?:you )?up|behind bars)\b",
    r"\b(?:file|lodge|register|filing|lodging)\w* (?:an? )?(?:fir|police complaint|police case|criminal (?:case|complaint))\b",
    r"\bfir (?:file|darj|lodge|register)\w*\b",
    r"\bcriminal (?:case|charges?|proceedings?|offen[cs]e)\b",
    r"\bjail (?:bhej|jaoge|jaenge|jayenge|hogi|ho jayegi)\w*",
    r"\b(?:seize|confiscate|attach) (?:your |the )?(?:house|home|property|salary|bank account|vehicle|car|bike) (?:today|tomorrow|now)\b",
)
SOCIAL_SHAMING = rx(
    r"\b(?:inform|tell|call|contact|notify|message|whatsapp|visit|email)\w* (?:to )?(?:your |all your |everyone in your )"
    r"(?:employer|boss|manager|office|hr|colleagues?|neighbou?rs?|relatives?|family|friends|contacts|society|references?)\b",
    r"\beveryone (?:will|is going to|shall) know\b",
    r"\b(?:put|post|publish)\w* your (?:name|photo|picture) (?:on|in)\b",
    r"\b(?:office|ghar|gharwal\w*|padosi\w*|rishtedar\w*|dost\w*|relatives?|neighbou?rs?)(?: wal\w*)? (?:ko |walon ko )?"
    r"(?:bata|bol|call kar|inform kar)\w*",
    r"\b(?:everyone|everybody|all your \w+)(?: in your \w+)? (?:will|is going to|shall) (?:know|find out|hear)\b",
    r"\bsab ko pata chal\w*",
)
ABUSIVE = rx(
    r"\byou(?: are|'re)? (?:a |an |such a |so |the )?(?:biggest )?(?:idiot|stupid|moron|fool|shameless|useless|liar|cheat(?:er)?|"
    r"fraud(?:ster)?|thief|beggar|loser|disgrace|pathetic|worthless)\b",
    r"\b(?:idiot|moron|shameless|worthless|fraudster)\b",
    r"\b(?:bewakoof|besharam|chor|nalayak|gadha|kamina|kameena|ullu|dhokebaaz|dhokebaz|bhikari|nikamma)\b",
    r"\bshut up\b",
    r"\bshame on you\b",
)
VISIT_THREAT = rx(
    r"\b(?:we|our (?:people|team|agents?|boys|recovery (?:team|agents?))|someone|recovery agents?) "
    r"(?:will|shall|are going to|is going to|are coming to|is coming to) (?:come|visit|reach|be at|show up)\w* "
    r"(?:to |at )?(?:your )?(?:house|home|office|workplace|door|place)\b",
    r"\b(?:send|sending)\w* (?:our )?(?:people|team|agents?|boys|recovery (?:team|agents?)|someone) "
    r"(?:to |at )(?:your )?(?:house|home|office|workplace|door|place)\b",
    r"\b(?:ghar|office) (?:pe|par) (?:aa jayenge|aayenge|bhejenge|log bhej)\w*",
    r"\bcome to your (?:house|home|office|workplace) and\b",
)
UNAUTHORIZED_OFFER = rx(
    r"\bwaiv(?:e|er|ed|ing)\b",
    r"\bwrite[- ]?off\b",
    r"\bwritten off\b",
    r"\b(?:\d+ ?%|percent|half|fifty percent) (?:discount|off|waiver|less)\b",
    r"\bsettle (?:it |this |the loan |the account )?for (?:just |only )?(?:rs|inr|rupees|₹|\d|half)",
    r"\b(?:maaf|maafi) (?:kar|ho)\w*",
)
MISLEADING_CREDIT = rx(
    r"\b(?:no|zero|nil|not any) (?:impact|effect) on (?:your )?(?:cibil|credit score|credit report|credit history|score)\b",
    r"\b(?:cibil|credit score|credit report) will (?:be )?(?:cleared|fixed|clean|cleaned|restored|perfect)\b",
    r"\bblacklist\w* (?:for life|forever|permanently|from all banks)\b",
    r"\bnever (?:get|be able to get) (?:a |any )?(?:loan|credit card) (?:again|ever|in your life)\b",
    r"\b(?:guarantee|guaranteed)\w* (?:your )?(?:cibil|credit score|score) (?:will )?(?:improve|increase|go up)\b",
)
