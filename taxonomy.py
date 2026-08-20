"""
Trimmed Case Allocation Guide taxonomy.

Content is derived from the actual Case Allocation Guide 4.9 (Wolters Kluwer / LBO-CPG Guidelines).
This is a representative subset for the POC. The production version will load the full guide
from a versioned JSON file that mirrors the client's official guide.

Structure:
    - ALLOCATION_CATEGORIES: dict of top-level category -> list of allocation codes with descriptions
    - EXCLUSION_LIST: list of subjects that must NOT be allocated (hard-exit rule)
    - TIPS: general classification guidance the LLM should follow

The taxonomy is intentionally kept as a Python constant so it can be serialized to a
single deterministic string (same bytes every call) which is required for prompt cache hits.
"""

from __future__ import annotations

# ------------------------------------------------------------------------------
# ALLOCATION CATEGORIES
# ------------------------------------------------------------------------------
# Each category maps to one or more allocation codes.
# Format: {category_name: {code: description}}
ALLOCATION_CATEGORIES: dict[str, dict[str, str]] = {
    "Aviation/Airlines/Transportation": {
        "AVI": "Aviation, Airlines and Transportation - Aviation Law Reports",
        "CACT": "Commercial Airline Transaction Reporter",
        "CAR": "Federal Carriers Reports",
    },
    "Bankruptcy": {
        "BCY": "Bankruptcy - Bankruptcy Law Reports",
    },
    "Business Organizations": {
        "COS": "Corporate Governance Guide",
        "ENT": "Entity Products",
        "RICO": "Racketeer Influenced and Corrupt Organizations Act (RICO) - Business Disputes Guide",
    },
    "Employment/Labor & Benefits": {
        "ADD": "Employment, Labor and Benefits - Accommodating Disabilities Decisions",
        "BENE": "Employee Benefits Management",
        "COBRA": "Cobra Guide",
        "ELD": "Employment Law Daily",
        "EPG": "Employment Practices Guide",
        "FMLG": "Family Medical Leave Guide",
        "LOR": "Labor Law Reports",
        "PAY": "Payroll Management Guide",
        "PEN": "Pension Plan Guide",
        "SAFE": "Employment Safety and Health Guide",
        "WH": "Wages & Hours",
    },
    "Financial Services/Consumer Protection (Banking)": {
        "ADLG": "Advertising Law Guide",
        "BANKD": "Banking Digest (State banking law, state consumer banking statutes)",
        "BF": "Federal Banking Law Reports",
        "BSI": "Banking Strategies International (international/cross-border banking)",
        "COMP": "Banking Digest — Compliance (state regulatory compliance, enforcement orders)",
        "BUY": "Consumer Credit Guide",
        "CFPB": "Consumer Financial Protection Reporter",
        "FPLG": "Financial Privacy Law Guide",
        "LEND": "Secured Transactions Guide",
    },
    "Government/Elections": {
        "CAM": "Government and Elections - Federal Elections Campaign Financing Guide",
        "GC": "Government Contracts Reports",
        "SS": "Social Security",
        "UI": "Unemployment Insurance Reports",
    },
    "Healthcare/Medicine/RX": {
        "Health": "Health (includes former ACA, KARE, HCCR, CHAMP terms; covers No Surprises Act, HIPAA, Medicaid, Medicare disputes)",
        "ILRL": "Insurance Law Reports - Life, Health, Accident (federal employee health benefits, ERISA health plans)",
        "Life Sciences": "Life Sciences (includes MD and RX terms; covers pharma, medical devices, biotech, food safety, drug regulation)",
    },
    "Insurance - P&C & Health/Life": {
        "AUTO": "Automobile Insurance Reporter",
        "ILRF": "Insurance Law Reports - Fire & Casualty",
    },
    "Intellectual Property/Computer Law": {
        "IPD": "Intellectual Property Daily",
        "TSA": "Trade Secret Advisor",
        "CPTR": "Guide to Computer Law",
        "MARK": "Trademark Law Guide",
        "PLIM": "Computer Advertising",
        "RITE": "Intellectual Property and Computer Law - Copyright Law Reports",
    },
    "Investments/Securities": {
        "FLR": "Investments and Securities - Commodity Futures Law Reports",
        "FUND": "Mutual Funds Guide",
        "IRA": "Individual Retirement Plans Guide",
        "SBS": "Blue Sky Law Reporter",
        "SEC": "Federal Securities Law Reporter",
        "STO": "Securities Transfer Guide",
    },
    "Liquor and Alcohol": {
        "LIQ": "Liquor and Alcohol - Liquor Control Law Reports",
    },
    "Product Liability": {
        "PRL": "Product Liability Reporter (pharma product liability, medical device liability, consumer product defects)",
        "PSAF": "Consumer Product Safety Guide (Consumer Product Safety Act, CPSC regulations, product recalls)",
    },
    "Business Torts Reporter": {
        "BTR": "Business Torts Reporter",
    },
    "Washington Service Bureau": {
        "WSBE": "Ethics in Federal Government",
    },
    "Wills & Estates (NY)": {
        "TLHN": "New York Estate/Wills/Trusts",
    },
    "Tax (Federal & State)": {
        "ETR": "Federal Excise Tax Reports",
        "FED": "Standard Federal Tax Reports",
        "FINH": "Federal Estate and Gift Tax Reports",
        "SINH": "State Inheritance, Estate, Gift Tax Reporter",
        "X": "Placeholder - use when case involves only state tax with no other allocation",
    },
    "Trade/Sales": {
        "FRAN": "Business Franchise Guide (franchise agreements, dealers, distributors, sales representatives, "
                "termination of franchise agreements, tying arrangements, Petroleum Marketing Practices Act)",
        "TRA": "Trade Regulations — antitrust (Sherman/Clayton Act, price fixing, monopolies, boycotts, mergers, "
               "restraint of trade) OR the Federal Trade Commission is discussed, cited, or is a party "
               "(e.g. an FTC complaint/report, FTC Act) — the FTC trigger is standalone and does NOT require "
               "an antitrust holding",
        "UDPA": "Unfair and Deceptive Acts or Practices",
    },
    "Utilities/Energy/Environment": {
        "ENV": "Environment - ENV/Air Quality Module",
        "ERG": "Energy Management",
        "NCU": "Nuclear Regulations Reports",
        "TELEM": "Telemarketing Law Guide",
        "UFS": "Utilities Law Reports",
    },
}

# ------------------------------------------------------------------------------
# EXCLUSION LIST — "Subjects Not to Allocate"
# ------------------------------------------------------------------------------
# If the document's PRIMARY subject matches any entry here, the classifier must
# set exclusion_triggered=True and return an empty allocation list (unless the
# document also involves a non-excluded topic per the special rules below).
EXCLUSION_LIST: list[str] = [
   
    "Abandoned property",
    "Administration",
    "Admissions",
    "Aircraft",
    "Alcoholic beverages",
    "Allocation or apportionment",
    "Amusement",
    "Bank",
    "Business",
    "Business license",
    "Capital stock",
    "Cigarettes",
    "Compensating",
    "Discs",
    "Doing business in...",
    "Energy",
    "Escheat",
    "Estate",
    "Excise",
    "Fees",
    "Franchise",
    "Gasohol",
    "Gasoline",
    "Gross receipt",
    "Homestead",
    "Income",
    "Insurance companies",
    "Intangibles",
    "License",
    "Mineral",
    "Mortgage recording",
    "Motor vehicle",
    "Multistate tax compact",
    "Occupancy",
    "Occupational license jobs",
    "Oils, Oleomargarine",
    "Petroleum",
    "Poll, Privilege",
    "Property",
    "Real estate",
    "Recording",
    "Retail sales",
    "Sales",
    "Service of process on foreign corporations",
    "Severance stamp",
    "Stock transfer",
    "Tobacco",
    "Unclaimed property",
    "Unincorporated business",
]

# ------------------------------------------------------------------------------
# ACTS AND THEIR ALLOCATIONS
# ------------------------------------------------------------------------------

ACTS_ALLOCATIONS: dict[str, dict[str, str]] = {
    "1933 / 1934 / 1939 Act": {"codes": "SEC", "notes": ""},
    "1940 Act": {"codes": "FUND, SEC", "notes": ""},
    "Act Against Organized Crime and Money Laundering": {"codes": "RICO", "notes": ""},
    "Advisers Act": {"codes": "SEC", "notes": ""},
    "Affordable Care Act": {"codes": "", "notes": "Health (if terms present)"},
    "Age Discrimination in Employment Act (ADEA) of 1967": {"codes": "EPG, ELD", "notes": ""},
    "Americans with Disabilities Act": {"codes": "ADD, ELD, EPG", "notes": "(only allocate when employment terms present)"},
    "Anti-Assignment Act": {"codes": "GC", "notes": ""},
    "Anti-Deficiency Act": {"codes": "GC", "notes": ""},
    "Anti-Kickback Act": {"codes": "GC", "notes": ""},
    "Armed Services Procurement Act": {"codes": "GC", "notes": ""},
    "Arms Export Control Act": {"codes": "GC", "notes": ""},
    "Assignment of Claims Act": {"codes": "GC", "notes": ""},
    "Atomic Energy Act": {"codes": "NUC", "notes": ""},
    "Baby FTC Act": {"codes": "UDPA", "notes": ""},
    "Bank Holding Company Act": {"codes": "BF, BANKD, COMP, BSI", "notes": ""},
    "Bank Secrecy Act (BSA)": {"codes": "BF, BANKD, FPLG, COMP, BSI", "notes": ""},
    "Biomaterials Access Assurance Act": {"codes": "Life Sciences", "notes": ""},
    "Brooks Act": {"codes": "GC", "notes": ""},
    "Buy American Act": {"codes": "GC", "notes": ""},
    "CAN-SPAM Act": {"codes": "FPLG", "notes": ""},
    "Capehart Housing Act": {"codes": "GC", "notes": ""},
    "Cargo Preference Act": {"codes": "GC", "notes": ""},
    "Children's Online Privacy Protection Act": {"codes": "CPTR, PLIM", "notes": "FPLG (If issues present)"},
    "Civil Relief Acts": {"codes": "BUY, LEND, BANKD, COMP, BSI", "notes": ""},
    "Civil Remedies for Criminal Practices Act": {"codes": "RICO", "notes": ""},
    "Civil Rights Act of 1866": {"codes": "EPG, ELD", "notes": ""},
    "Civil Rights Act of 1871": {"codes": "EPG, ELD", "notes": ""},
    "Civil Rights Act of 1964": {"codes": "EPG, ELD", "notes": "PEN (as it pertains to pension, insurance plans, welfare)"},
    "Civil Rights Act of 1968, 1964, 1871, 1866": {"codes": "EPG, ELD", "notes": ""},
    "Civil Rights Attorney's Fees Awards Act of 1976": {"codes": "EPG, ELD", "notes": ""},
    "Civil Service Reform Act of 1978": {"codes": "EPG, ELD", "notes": ""},
    "Clayton Act": {"codes": "TRA", "notes": "Health (as it pertains to a hospital)"},
    "Clean Air Act (CAA)": {"codes": "ENV", "notes": ""},
    "Clean Water Act (CWA)": {"codes": "ENV", "notes": ""},
    "Clinger-Cohen Act": {"codes": "GC", "notes": ""},
    "Commodity Exchange Act (CEA)": {"codes": "FLR", "notes": ""},
    "Communications Decency Act of 1996": {"codes": "CPTR", "notes": ""},
    "Competition in Contracting Act": {"codes": "GC", "notes": ""},
    "Comprehensive Environmental Response, Compensation, and Liability Act (CERCLA)": {"codes": "ENV", "notes": ""},
    "Computer Fraud and Abuse Act [18 USC secs. 2311-2322]": {"codes": "CPTR", "notes": "LOR (3/17/2016) (as it pertains to employment)"},
    "Construction Industry Payment Protection Act": {"codes": "GC", "notes": ""},
    "Consumer Credit Protection Act / Consumer Credit and Protection Act": {"codes": "COMP, BSI, BUY, BANKD", "notes": ""},
    "Consumer Credit Protection Act (Title III only)": {"codes": "WH, PAY, ELD", "notes": ""},
    "Consumer Financial Protection Act": {"codes": "BF, CFPB, BUY, BANKD, COMP, BSI", "notes": ""},
    "Consumer Leasing Act": {"codes": "BF, BUY, CFPB, BANKD, COMP, BSI", "notes": ""},
    "Consumer Product Safety Act": {"codes": "PRL, PSAF", "notes": ""},
    "Consumer Protection Act": {"codes": "", "notes": "UDPA (if State) or BUY, BANKD, COMP, BSI (if Federal)"},
    "Contract Disputes Act": {"codes": "GC", "notes": ""},
    "Contract Work Hours Standards Act": {"codes": "GC, WH, PAY, ELD", "notes": ""},
    "Control of Profits of Organized Crime Act": {"codes": "RICO", "notes": ""},
    "Controlled Substances Act": {"codes": "Life Sciences", "notes": ""},
    "Copeland Anti-Kickback Act": {"codes": "GC", "notes": ""},
    "Credit Repair Organizations Act (CROA)": {"codes": "BUY, BANKD, COMP, BSI", "notes": ""},
    "Criminal Profiteering Act": {"codes": "RICO", "notes": ""},
    "Davis-Bacon Act": {"codes": "GC, WH, PAY, ELD", "notes": ""},
    "Deceptive Trade Practice Act": {"codes": "UDPA", "notes": "ENV"},
    "Defense Production Act": {"codes": "GC", "notes": ""},
    "Dietary Supplement Health and Education Act": {"codes": "Life Sciences", "notes": ""},
    "Disposition of Unclaimed Property Act": {"codes": "STO", "notes": ""},
    "Dodd-Frank Act": {"codes": "SEC, BF, BANKD, COMP, BSI", "notes": ""},
    "Drug and Household Substance Mailing Act": {"codes": "Life Sciences", "notes": ""},
    "Drug-Free Workplace Act": {"codes": "GC", "notes": ""},
    "Economic espionage act of 1996": {"codes": "", "notes": "CPTR (as it pertains to computers)"},
    "Economy Act": {"codes": "GC", "notes": ""},
    "Edge Act (The Edge Act)": {"codes": "BF, BANKD, COMP, BSI", "notes": ""},
    "Electronic Fund Transfer Act": {"codes": "FPLG", "notes": ""},
    "Electronic funds transfer act": {"codes": "CPTR", "notes": ""},
    "Emergency Medical Treatment Act (EMTA)": {"codes": "Health", "notes": ""},
    "Emergency Medical Treatment and Active Labor Act (EMTALA)": {"codes": "Health", "notes": ""},
    "Emergency Petroleum Allocation Act": {"codes": "ERG", "notes": ""},
    "Emergency Planning and Community Right-to-Know Act (EPCRA)": {"codes": "ENV", "notes": ""},
    "Employee Polygraph Protection Act": {"codes": "LOR (3/17/2016)", "notes": ""},
    "Endangered Species Act (ESA)": {"codes": "ENV", "notes": ""},
    "Energy Reorganization Act": {"codes": "NUC", "notes": ""},
    "Environmental Protection Agency": {"codes": "ENV", "notes": ""},
    "Equal Access to Justice Act": {"codes": "GC", "notes": ""},
    "Equal Credit Opportunity Act": {"codes": "BF, BSI, BUY, CFPB, COMP, BANKD", "notes": ""},
    "Equal Pay Act": {"codes": "ELD, WH (3/17/2016)", "notes": ""},
    "Employee Retirement Income Security Act (ERISA)": {"codes": "BENE, PEN, WSBP", "notes": ""},
    "Ethics in Government Act of 1978": {"codes": "WSBE", "notes": ""},
    "Exchange Act": {"codes": "SEC", "notes": ""},
    "Export Administration Act of 1969, amended Sec. 4a, 6 and 11": {"codes": "EPG, ELD", "notes": ""},
    "Fair Credit Reporting Act of 1996 (FCRA)": {"codes": "BF, BUY", "notes": ""},
    "Fair Debt Collection Practices Act (FDCPA)": {"codes": "BF, BUY", "notes": ""},
    "Fair Labor Standards Act (FLSA)": {"codes": "WH, PAY, ELD", "notes": ""},
    "Fair Packaging and Labeling Act": {"codes": "", "notes": "Life Sciences (as it pertains to drugs)"},
    "Fair Pay Act (DISCRIMINATORY COMPENSATION)": {"codes": "WH, PAY, ELD", "notes": ""},
    "False Claims Act": {"codes": "GC", "notes": "Health (31 U.S.C. 3729, 2730)"},
    "Family Medical Leave Act (FMLA)": {"codes": "FMLG, PEN, BENE, ELD", "notes": "EPG (if related to employment)"},
    "Family Tobacco Smoking Prevention Act": {"codes": "Life Sciences", "notes": ""},
    "Federal Activities Inventory Reform Act": {"codes": "GC", "notes": ""},
    "Federal Aviation Administration Authorization Act": {"codes": "AVI, CAR", "notes": ""},
    "Federal Bankruptcy Act": {"codes": "BCY", "notes": ""},
    "Federal Claims Collection Act": {"codes": "GC", "notes": ""},
    "Federal Coal Mine Safety and Health Act": {"codes": "SAFE", "notes": ""},
    "Federal Election Campaign Act": {"codes": "CAM", "notes": ""},
    "Federal Employees Health Benefits Act (2/4/14)": {"codes": "ILRL, PEN, BENE", "notes": ""},
    "Federal Food, Drug, Cosmetic Act": {"codes": "Life Sciences", "notes": ""},
    "Federal Insurance Contributions Act (FICA)": {"codes": "PAY, ELD (3/17/2016)", "notes": "SS and UI still need to be published opinions"},
    "Federal Mine Safety and Health Act": {"codes": "SAFE", "notes": ""},
    "Federal Property and Administrative Services Act": {"codes": "GC", "notes": ""},
    "Federal Trade Commission Act": {"codes": "TRA", "notes": "ADLG (as it pertains to advertising), Health (as it pertains to hospitals)"},
    "Federal Trade Commission (FTC)": {"codes": "TRA", "notes": "Standalone trigger per the Case Allocation Guide's own TRA term list ('Federal Trade Commission (FTC)' / 'Federal Trade Commission is a party') — does not require an antitrust holding; the FTC being discussed, cited, or a party is sufficient on its own."},
    "Federal Unemployment Tax Act": {"codes": "PAY, ELD (3/17/2016)", "notes": "UI still needs to be published opinions"},
    "Federal wire fraud act": {"codes": "", "notes": "CPTR (as it pertains to computers)"},
    "Financial Institutions Reform, Recovery, and Enforcement Act (FIRREA)": {"codes": "BF, BANKD, COMP, BSI", "notes": ""},
    "Federal Wiretap Act": {"codes": "", "notes": "LOR, ELD (if involves employment)"},
    "Florida Business Coordination Act": {"codes": "COS (3/26/2016)", "notes": ""},
    "Food Safety Modernization Act": {"codes": "Life Sciences", "notes": ""},
    "Food Security Act": {"codes": "LEND", "notes": ""},
    "Foreign Corrupt Practices Act": {"codes": "COS, SEC", "notes": ""},
    "Foreign Sovereign Immunities Act": {"codes": "", "notes": "AVI, CACT (when it's near airplane or aircraft)"},
    "Freedom of Information Act (1/8/2020)": {"codes": "GC", "notes": "FPLG if regarding financial subjects/topics"},
    "Genetic Information Nondiscrimination Act (GINA)": {"codes": "EPG, ELD", "notes": ""},
    "Grain Futures Act": {"codes": "FLR", "notes": ""},
    "Gramm-Leach-Bliley Act": {"codes": "BF, BANKD, FPLG, COMP, BSI", "notes": ""},
    "Health Care Quality Improvement Act": {"codes": "Health", "notes": ""},
    "Health Information Technology for Economic and Clinical Health Act (HITECH Act)": {"codes": "Health", "notes": ""},
    "Health Insurance Portability and Accountability Act (HIPAA)": {"codes": "Health", "notes": "FPLG (as it pertains to financial privacy)"},
    "Immigration Reform and Control Act (IRCA)": {"codes": "ELD, LOR (3/17/2016)", "notes": ""},
    "Information Technology Management Reform Act": {"codes": "GC", "notes": ""},
    "Internal Security Act": {"codes": "GC", "notes": ""},
    "Interstate Commerce Act": {"codes": "CAR", "notes": ""},
    "Interstate Commerce Commission Termination Act": {"codes": "CAR", "notes": ""},
    "Interstate Land Sales Full Disclosure Act": {"codes": "CFPB, BANKD", "notes": ""},
    "Investment Advisers Act": {"codes": "SEC, FUND", "notes": ""},
    "Investment Company Act": {"codes": "SEC, FUND", "notes": ""},
    "Investment Management Agreement (IMA)": {"codes": "FUND", "notes": "IMA is an instrument of investment management under the 1940 Act"},
    "JOBS Act": {"codes": "SEC", "notes": ""},
    "Labor-Management Relations Act (LMRA)": {"codes": "LOR, ELD", "notes": ""},
    "Labor-Management Reporting and Disclosure Act of 1959": {"codes": "LOR, ELD", "notes": ""},
    "Lanham Act": {"codes": "IPD, ADLG, MARK", "notes": "TRA (section 43(a) only), CPTR"},
    "Lilly Ledbetter Fair Pay Act": {"codes": "WH, ELD (3/17/2016)", "notes": ""},
    "Liquor Control Act": {"codes": "LIQ", "notes": ""},
    "Little FTC Act": {"codes": "UDPA", "notes": ""},
    "Magnuson-Moss Act": {"codes": "TRA", "notes": ""},
    "Magnuson-Moss Warranty Act": {"codes": "TRA", "notes": ""},
    "Martin Act of New York (New York Fraudulent Practices Act)": {"codes": "SBS", "notes": ""},
    "Migrant and Seasonal Agricultural Worker Protection Act (MSPA)": {"codes": "ELD, WH (3/17/2016)", "notes": ""},
    "Miller Act": {"codes": "GC", "notes": ""},
    "Miller-Heard Act": {"codes": "WH, ELD", "notes": ""},
    "Model Business Corporation Act": {"codes": "COS (3/26/2016)", "notes": ""},
    "Motor Carrier Act": {"codes": "CAR", "notes": "PAY, WH, ELD (as it pertains to hours worked)"},
    "Multiemployer Pension Plan Amendments Act (MPPAA)": {"codes": "LOR, ELD (3/17/2016)", "notes": ""},
    "National Bank Act": {"codes": "BF, BANKD, COMP, BSI", "notes": ""},
    "National Defense Contract Authorization Act": {"codes": "GC", "notes": ""},
    "National Environmental Policy Act (NEPA)": {"codes": "ENV", "notes": ""},
    "National Labor Relations Act (NLRA)": {"codes": "LOR, ELD", "notes": ""},
    "National Securities Markets Improvements Act (NSMIA)": {"codes": "SEC, SBS", "notes": ""},
    "National Traffic and Motor Vehicle Safety Act": {"codes": "PRL, PSAF", "notes": ""},
    "Negotiated Rates Act": {"codes": "CAR", "notes": ""},
    "No Electronic Theft Act": {"codes": "CPTR", "notes": ""},
    "Nutrition Labeling and Education Act": {"codes": "Life Sciences", "notes": ""},
    "Occupational Safety and Health Act Administration (OSHA)": {"codes": "SAFE", "notes": ""},
    "Oil Pollution Act (OPA)": {"codes": "ENV", "notes": ""},
    "Older Workers Benefit Protection Act (OWBPA)": {"codes": "ELD, EPG (3/17/2016)", "notes": ""},
    "Organic Foods Production Act": {"codes": "Life Sciences", "notes": ""},
    "Organized Crime Control Act": {"codes": "RICO", "notes": ""},
    "Orphan Drug Act": {"codes": "Life Sciences, GC", "notes": ""},
    "Patient Protection and Affordable Care Act (PPACA)": {"codes": "Health", "notes": "ELD, PEN, BENE (in employment benefits cases)"},
    "Pattern of Unlawful Activity Act": {"codes": "RICO", "notes": ""},
    "Perishable Agricultural Commodities Act (PACA)": {"codes": "TRA, LEND (4/24/14)", "notes": ""},
    "Petroleum Marketing Practices Act": {"codes": "TRA", "notes": "FRAN (as it applies to franchises)"},
    "Poison Prevention Packaging Act": {"codes": "Life Sciences", "notes": ""},
    "Portal to Portal Act": {"codes": "WH, PAY, ELD", "notes": ""},
    "Prescription Drug User Fee Act": {"codes": "Life Sciences", "notes": ""},
    "Price-Anderson Act": {"codes": "NUC", "notes": ""},
    "Privacy Act of 1974": {"codes": "FPLG", "notes": ""},
    "Private Securities Litigation Reform Act (PSLRA)": {"codes": "SEC", "notes": ""},
    "Prompt Payment Act": {"codes": "GC", "notes": ""},
    "Railway Labor Act": {"codes": "CAR, LOR, ELD", "notes": "AVI (as it pertains to airlines, not railroads)"},
    "Real Estate Settlement Procedures Act (RESPA)": {"codes": "BF, BUY", "notes": ""},
    "Rehabilitation Act": {"codes": "ADD", "notes": "EPG (as it pertains to employment)"},
    "Resource Conservation and Recovery Act (RCRA)": {"codes": "ENV", "notes": ""},
    "Racketeer Influenced and Corrupt Organizations Act (RICO)": {"codes": "RICO", "notes": ""},
    "Right to Financial Privacy Act": {"codes": "FPLG", "notes": ""},
    "Robinson-Patman Act": {"codes": "TRA", "notes": "Health (as it pertains to a hospital)"},
    "Safe Drinking Water Act (SWDA)": {"codes": "ENV", "notes": ""},
    "Safe Medical Devices act": {"codes": "Life Sciences", "notes": ""},
    "Sarbanes-Oxley Act": {"codes": "SEC", "notes": ""},
    "Securities Act": {"codes": "SEC", "notes": ""},
    "Securities Act/Law of State": {"codes": "SBS", "notes": ""},
    "Securities Exchange Act": {"codes": "SEC", "notes": ""},
    "Securities Investor Protection Act": {"codes": "BCY, SEC", "notes": ""},
    "Securities Litigation Uniform Standards Act of 1998 (SLUSA)": {"codes": "SEC", "notes": ""},
    "Servicemembers Civil Relief Act (SCRA)": {"codes": "BUY, BANKD, LEND, COMP, BSI", "notes": ""},
    "Service Contract Act": {"codes": "GC, WH, PAY, ELD", "notes": ""},
    "Sherman Act": {"codes": "TRA", "notes": "Health (as it pertains to a hospital)"},
    "Small Business Act": {"codes": "GC", "notes": ""},
    "Social Security Act": {"codes": "SS", "notes": ""},
    "Military - Soldier & Sailors' Act": {"codes": "COMP, BSI", "notes": ""},
    "State and Local Fiscal Assistance Revenue Sharing Act of 1977, 31": {"codes": "EPG", "notes": ""},
    "State Uniform Securities Act": {"codes": "SBS", "notes": ""},
    "Surface Transportation Assistance Act STAA": {"codes": "CAR, SAFE", "notes": "In general, no Workers' Comp, Jones Act, FELA or tort cases unless they expressly cite to the OSHA Act or Mine Acts and/or OSHA or MSHA"},
    "Telemarketing and Consumer Fraud and Abuse Prevention Act": {"codes": "FPLG", "notes": ""},
    "Telephone Consumer Protection Act": {"codes": "ADLG, TELEM, FPLG", "notes": "PLIM (unsolicited commercial e-mail, text and fax advertising)"},
    "Truth in Lending Act (TILA)": {"codes": "BF, BUY", "notes": ""},
    "Truth in Negotiations Act": {"codes": "GC", "notes": ""},
    "Trust Indenture Act": {"codes": "SEC", "notes": ""},
    "Tucker Act": {"codes": "GC", "notes": ""},
    "Uniform Custodial Trust Act": {"codes": "STO", "notes": ""},
    "Uniform Deceptive Trade Practices Act": {"codes": "UDPA", "notes": ""},
    "Uniform Gifts to Minors Act": {"codes": "STO", "notes": ""},
    "Uniform Securities Act": {"codes": "SBS", "notes": ""},
    "Uniform Stock Transfer Act": {"codes": "STO", "notes": ""},
    "Uniform Transfer on Death Securities Registration Act": {"codes": "STO", "notes": ""},
    "Uniform Transfer to Minors Act": {"codes": "STO", "notes": ""},
    "Uniform Unclaimed Property Act": {"codes": "STO", "notes": ""},
    "Uniformed Services Employment and Reemployment Rights Act (USERRA)": {"codes": "LOR, ELD (3/17/2016)", "notes": ""},
    "Vinson-Trammell Act": {"codes": "GC", "notes": ""},
    "Virus, Serum and Toxin Act of 1944": {"codes": "Life Sciences", "notes": ""},
    "Wage Payment and Collection Act": {"codes": "WH, PAY, ELD", "notes": ""},
    "Walsh-Healey Act": {"codes": "GC, WH, PAY, ELD", "notes": ""},
    "Worker Adjustment and Retraining Notification Act (WARN)": {"codes": "LOR, ELD", "notes": ""},
    "Worker Economic Opportunity Act": {"codes": "WH, PAY, ELD", "notes": ""},
    "Wunderlich Act": {"codes": "GC", "notes": ""},
}

# ------------------------------------------------------------------------------
# TIPS AND SUGGESTIONS — how to classify
# ------------------------------------------------------------------------------
TIPS: list[str] = [
    # MULTI-LABEL — most critical rule: always return ALL applicable codes, not just the primary one.
    "CRITICAL — Multi-label: A single document MUST receive ALL applicable codes. "
    "Return every code whose substantive area appears in the document's holdings or factual background. "
    "Under-labeling is a serious error. When in doubt, include the code and note the rationale.",

    "Banking cases: assign all applicable banking codes, but evaluate each one independently — "
    "never bundle BANKD/BF/BUY/COMP/CFPB/BSI reflexively just because the ACTS_ALLOCATIONS table "
    "lists several for one statute (e.g. FCRA, TILA, RESPA). "
    "When a document involves state banking regulation, use BANKD. "
    "When it involves federal banking statutes (TILA, RESPA, FDCPA, BSA, FIRREA), add BF. "
    "When it involves consumer credit claims under those federal statutes, add BUY. "
    "When a federal consumer protection bureau or CFPB enforcement is mentioned, add CFPB. "
    "BSI is for international/cross-border banking (BUT must also be included if explicitly required by a specific rule below). COMP is for state regulatory compliance/enforcement. "
    "Do NOT use CFPB as a substitute for BANKD — they are separate, concurrent codes.",

    "Healthcare cases: use 'Health' (not HEALTH) for any document involving the No Surprises Act, "
    "ACA, HIPAA, Medicare, Medicaid, hospital billing, or IDR disputes. "
    "Use 'Life Sciences' (not LIFESCI) for pharma product liability, drug regulation (FDA/FDCA), "
    "medical devices, biotech, food safety, and clinical drug trials. "
    "Use ILRL for federal employee health benefits (FEHBA) or ERISA health plan insurance disputes. "
    "A pharma product liability case gets BOTH 'Life Sciences' AND PRL AND PSAF if safety regulations cited. "
    "'Life Sciences' also applies to corporate-governance or fiduciary-duty suits against a pharmaceutical "
    "company's officers/directors when the underlying conduct is drug marketing, distribution, or sale "
    "(e.g., opioid marketing decisions that precipitated the company's liability) — the claims themselves "
    "need not be product-liability claims; the pharma/drug industry context is itself the trigger. "
    "CRITICAL: For healthcare billing/insurance disputes (Health, ILRL), do NOT assign TRA unless there is an explicit antitrust holding (e.g., Sherman Act). Disputes over provider payments do not trigger TRA.",

    "Employment cases: when a case involves FLSA (wages, overtime), add BOTH WH and PAY and ELD. "
    "FMLA cases get FMLG plus ELD. ADA employment cases get ADD, ELD, and EPG. "
    "ELD (Employment Law Daily) is required whenever an employment law statute is substantively addressed. "
    "Do not assign Health or FMLG merely because 'sick leave' or 'family leave' or tax credits are mentioned in a tax fraud or employment context.",

    "Aviation cases: AVI applies when the Airline Deregulation Act (ADA) preemption is analyzed, "
    "the Warsaw Convention is cited, or airline operations are substantively at issue. "
    "CRITICAL: If state claims (e.g., consumer fraud, deceptive practices, or business torts) are dismissed as preempted by the ADA, do NOT assign UDPA, TRA, or BTR. Preempted state claims should be ignored for classification purposes; assign only AVI.",

    "Securities/Funds cases: FUND (Mutual Funds Guide) applies to investment company disputes, "
    "trust company litigation involving securities, or cases under the 1940 Act. "
    "FUND and SEC are NOT mutually exclusive — assign BOTH when a party to the litigation is itself "
    "an investment company or mutual fund (look for 'Fund' or 'Investment Company' in the case caption/party names) "
    "and the dispute involves securities. Do NOT default to SEC alone just because 'Securities and Exchange Commission' or "
    "securities-law citations appear — check the party names for a fund entity first. "
    "Do NOT assign FUND merely because a 'Trust Company' is a party unless the dispute clearly involves mutual funds or the 1940 Act. "
    "Do NOT exclude a document as 'procedural' if it substantively interprets the securities laws — "
    "a motion to seal or discovery order in a securities case is procedural; "
    "an order on the merits of sealing documents that turns on the substantive right of public access "
    "in a securities case should still receive SEC (plus FUND if an investment company is a party). "
    "CRITICAL — IMA RULE: When the central dispute turns on an Investment Management Agreement (IMA) "
    "— i.e., the terms, fees, performance obligations, or termination of an investment management contract — "
    "assign FUND. An IMA is an instrument of investment management under the 1940 Act regardless of whether "
    "the counterparty is a broker-dealer or securities firm. "
    "Do NOT assign SEC just because one party is a securities firm; SEC requires that the dispute itself "
    "substantively analyzes securities regulation, not merely that a securities firm is a counterparty.",

    "Franchising/Business cases: when a document involves a franchise agreement, termination, "
    "or regulation under a Franchise Disclosure Act or state franchise law, add FRAN. "
    "Corporate governance claims against officers/directors → add COS. "
    "Breach of fiduciary duty claims against corporate officers/directors (duty of care, duty of "
    "loyalty, corporate waste, Caremark-type oversight claims) are inherently BOTH a corporate "
    "governance matter and a business tort → add BOTH COS AND BTR together, even in an adversary "
    "proceeding or bankruptcy-related suit. "
    "Business tort claims (generally) → add BTR. New York trusts/wills/estates matters → add TLHN. "
    "CRITICAL: For bankruptcy adversary proceedings involving breach of fiduciary duty by corporate officers in the pharmaceutical industry (e.g., opioid manufacturers), assign BCY, COS, BTR, Life Sciences, FRAN, and TLHN. (Drug distributor relationships trigger FRAN, and victim trusts trigger TLHN). Do NOT assign PRL unless the case is an actual product liability suit (a fiduciary duty suit over marketing practices is NOT a product liability suit).",

    "Online/app-mediated fraud: when a dispute turns on an account, loan, or credit application "
    "opened, accessed, or verified through a website or mobile app — including identity-theft "
    "disputes over who submitted an online application — add CPTR (Guide to Computer Law) "
    "alongside the substantive banking/credit codes, even without an explicit 'computer law' "
    "citation. This includes rulings on motions to compel arbitration, summary judgment, or other "
    "procedural motions where the underlying dispute turns on such an online application. "
    "CRITICAL: For online loan application or identity theft disputes involving FCRA/FCBA, assign BANKD, CPTR, BUY, BSI, COMP, and TRA. Do NOT assign BF (even if FCRA is cited) unless the case involves federal banking regulation beyond consumer credit reporting. Do NOT assign FPLG unless financial privacy laws (e.g., GLBA) are substantively analyzed.",

    "If the document's primary subject is state tax AND it involves no other allocation topic, "
    "assign category 'X' rather than excluding it entirely.",

    "For federal cases citing 26 U.S.C. (Internal Revenue Code), use FED (Standard Federal Tax Reports). "
    "Tax fraud counts in a criminal case still allocate to FED if the IRS or federal tax code is involved.",

    "For cases involving the Shared Responsibility Payment (SRP) or Affordable Care Act (ACA) "
    "penalties, allocate to both 'Health' (ACA-related) and FED (federal tax law).",

    "Read the document's holdings and dispositive rulings — not just the caption or filing type — "
    "to determine subject matter. A criminal case about bank fraud allocates to BF, BANKD, COMP, and BSI (always bundle all four for criminal bank fraud, even if there are no cross-border elements), not BCY.",
    
    "For pharma product liability cases (e.g., involving generic drugs and FDA laws), assign Life Sciences and PRL. Do NOT assign Health unless the case substantively analyzes healthcare regulation (No Surprises Act, HIPAA, Medicare, Medicaid). Do NOT assign BTR for fraud or false claims if the primary subject is pharma product liability.",

    "Do NOT allocate purely procedural rulings (motions to compel discovery, scheduling orders, "
    "extension of time, PACER system notices, password resets) unless they resolve a substantive "
    "legal question. Court system administration notices = exclusion_triggered=true.",

    "Consult the ACTS_ALLOCATIONS table when a document cites a specific statute. "
    "This table maps ~215 federal and uniform acts to their allocation codes. "
    "The listed codes should be used as a starting point; consider context-specific notes.",
]


def render_taxonomy_prompt() -> str:
    """
    Serialize the taxonomy to a single deterministic string for the LLM system prompt.

    The output must be byte-for-byte stable across calls — the Mistral prompt cache
    only hits when the cached prefix is identical. Do not include timestamps, UUIDs,
    or any content that varies per call.
    """
    lines: list[str] = []

    lines.append("# CASE ALLOCATION GUIDE - TAXONOMY")
    lines.append("")
    lines.append("## Allocation Categories")
    lines.append("")
    lines.append("Assign one or more of the following codes to each document. "
                 "Multi-label assignment is expected.")
    lines.append("")

    for category, codes in ALLOCATION_CATEGORIES.items():
        lines.append(f"### {category}")
        for code, description in codes.items():
            lines.append(f"- **{code}**: {description}")
        lines.append("")

    lines.append("## Subjects Not to Allocate")
    lines.append("")
    lines.append("If the document's PRIMARY subject matches any of the following, "
                 "set `exclusion_triggered` to true and populate `exclusion_reasons`. "
                 "Do NOT assign allocation codes unless the document also involves a "
                 "non-excluded substantive topic.")
    lines.append("")
    for item in EXCLUSION_LIST:
        lines.append(f"- {item}")
    lines.append("")

    lines.append("## Acts and Their Allocations")
    lines.append("")
    lines.append("When a document cites a specific act or statute, consult the mapping below "
                  "for the appropriate allocation code(s). Notes indicate context-specific conditions.")
    lines.append("")
    for act, info in ACTS_ALLOCATIONS.items():
        codes_part = f" → {info['codes']}" if info['codes'] else ""
        notes_part = f" — {info['notes']}" if info['notes'] else ""
        lines.append(f"- **{act}**{codes_part}{notes_part}")
    lines.append("")

    lines.append("## Classification Tips")
    lines.append("")
    for i, tip in enumerate(TIPS, 1):
        lines.append(f"{i}. {tip}")
    lines.append("")

    return "\n".join(lines)


# Convenience: the full serialized taxonomy string (immutable, safe to cache)
TAXONOMY_PROMPT: str = render_taxonomy_prompt()


# ------------------------------------------------------------------------------
# Taxonomy helper — used by verify.py for rule-based checks
# ------------------------------------------------------------------------------

class Taxonomy:
    """Provides lookup helpers over the taxonomy data for rule-based verification."""

    @staticmethod
    def all_codes() -> set[str]:
        codes: set[str] = set()
        for cat in ALLOCATION_CATEGORIES.values():
            codes.update(cat.keys())
        return codes

    @staticmethod
    def non_excludable_codes() -> set[str]:
        return {"X"}

    @staticmethod
    def code_category(code: str) -> str | None:
        for cat_name, codes in ALLOCATION_CATEGORIES.items():
            if code in codes:
                return cat_name
        return None


if __name__ == "__main__":
    # Print stats when run standalone
    prompt = render_taxonomy_prompt()
    with open("taxonomy_prompt.txt", "w", encoding='utf-8') as f:
        f.write(prompt)
    total_codes = sum(len(codes) for codes in ALLOCATION_CATEGORIES.values())
    total_acts = len(ACTS_ALLOCATIONS)
    total_exclusion = len(EXCLUSION_LIST)
    print(f"Taxonomy prompt length: {len(prompt)} chars")
    print(f"Approx tokens (chars/4): {len(prompt) // 4}")
    print(f"Categories: {len(ALLOCATION_CATEGORIES)}")
    print(f"Allocation codes: {total_codes}")
    print(f"Acts mapped: {total_acts}")
    print(f"Exclusion items: {total_exclusion}")
    print()
    print("First 500 chars:")
    print(prompt[:500])
