# ACRN — Architecture Diagram

## System Overview

```mermaid
graph TB
    subgraph Input["Input Layer"]
        PDF[PDF Files]
        DOCX[DOCX Files]
        HTML[HTML Files]
    end

    subgraph Stage1["Stage 1: Validation"]
        V[validate.py]
        V -->|PyMuPDF| V1[Check: corruption/password/emptiness]
        V -->|python-docx| V2[Check: corruption/empty paragraphs]
        V -->|BeautifulSoup| V3[Check: emptiness/text content]
        V --->|is_valid?| V4{Pass?}
    end

    subgraph Stage2["Stage 2: Ingestion"]
        I[ingest.py]
        I -->|pymupdf4llm| IPDF[Text-Layer PDF → Markdown]
        I -->|Mistral OCR API| IOCR[Scanned PDF → OCR → Markdown]
        I -->|python-docx| IDOCX[DOCX → Plain Text]
        I -->|BeautifulSoup + markdownify| IHTML[HTML → Markdown]
    end

    subgraph Stage3["Stage 3: Classification"]
        C[classify.py]
        T[taxonomy.py]
        P[preprocess.py]
        VF[verify.py]
        CA[cache.py]
        C -->|System Prompt + Taxonomy| T
        C -->|Text Cleaning| P
        C -->|Rule-Based Check| VF
        C -->|Content-Hash Lookup| CA
        C -->|Fast Path| M1[mistral-small-latest]
        C -->|Escalate Path| M2[mistral-large-latest]
    end

    subgraph Output["Output Layer"]
        OJ[(JSON Results)]
        OM[(Markdown Text)]
        OB[(Batch Summary)]
    end

    Input --> Stage1
    Stage1 -->|if valid| Stage2
    Stage2 -->|markdown| Stage3
    Stage3 --> Output
```

## Detailed Pipeline Flow

```mermaid
flowchart LR
    F[File Path] --> VAL{validate.py}
    VAL -->|Invalid| SKIP[Skip File]
    VAL -->|Valid| ING{ingest.py}
    
    ING -->|PDF| P1[pymupdf4llm]
    P1 -->|Scanned?| OCR[Mistral OCR]
    P1 -->|Text Layer| MD[(Markdown)]
    
    ING -->|DOCX| D1[python-docx]
    D1 --> MD
    
    ING -->|HTML| H1[BeautifulSoup]
    H1 --> MD
    
    MD --> PRE[preprocess.py]
    PRE --> CLEAN[Cleaned Text]
    
    CLEAN --> CACHE{cache.py}
    CACHE -->|Cache Hit| CR[ClassificationResult]
    CACHE -->|Cache Miss| CL{classify.py}
    
    CL --> TAX[taxonomy.py]
    CL --> LLM1[Mistral Small]
    LLM1 --> VER[verify.py]
    VER -->|Pass| CR
    VER -->|Fail| LLM2[Mistral Large]
    LLM2 --> CR
    
    CR --> OUT[Output Files]
    OUT --> JSON[(.json)]
    OUT --> MD_FILE[(.md)]
    OUT --> SUMMARY[(batch_summary.json)]
```

## Module Dependency Graph

```mermaid
graph RL
    main.py --> validate.py
    main.py --> ingest.py
    main.py --> preprocess.py
    main.py --> classify.py
    main.py --> cache.py
    classify.py --> taxonomy.py
    classify.py --> verify.py
```

## Classification Model Cascade

```mermaid
stateDiagram-v2
    [*] --> FastClassify: mistral-small-latest
    FastClassify --> Verify: Rule-Based Check
    Verify --> HighConfidence: Confidence=High & No Issues
    Verify --> Escalate: Confidence≠High or Issues Found
    Escalate --> LLMVerify: mistral-large-latest + Tool Calls
    LLMVerify --> Retry: Issues Found (max 1)
    LLMVerify --> HighConfidence: All Checks Pass
    Retry --> HighConfidence: Retry Succeeds
    Retry --> FlaggedForReview: Retry Fails
    HighConfidence --> [*]
    FlaggedForReview --> [*]
```

## Data Flow

```mermaid
flowchart TB
    subgraph Files
        IN[Input Files\nPDF/DOCX/HTML]
        O1["{name}.json\nMetadata + Results"]
        O2["{name}.md\nExtracted Text"]
        O3["_batch_summary.json\nAggregated Stats"]
    end

    subgraph Processing
        V[validate.py\nPre-flight Checks]
        I[ingest.py\nText Extraction]
        P[preprocess.py\nText Cleaning]
        CL[classify.py\nLLM Classification]
    end

    subgraph Storage
        DB[(SQLite Cache\ncontent_hash → result)]
        TAX[Taxonomy\nAllocation Codes]
    end

    IN -->|file path| V
    V -->|ValidationResult| I
    I -->|IngestResult| P
    P -->|cleaned markdown| CL
    CL -->|check hash| DB
    DB -->|cache hit| CL
    CL -->|load| TAX
    CL -->|ClassificationResult| O1
    CL -->|result stored| DB
    P -.->|markdown copy| O2
    V -.->|summary stats| O3
    I -.->|usage stats| O3
    CL -.->|token stats| O3
```

## Technology Stack

```mermaid
quadrantChart
    title ACRN Technology Stack
    x-axis "Cost" --> "Free"
    y-axis "Local" --> "Cloud"
    quadrant-1 "Cloud Services"
    quadrant-2 "Local Processing"
    quadrant-4 "Free Cloud"
    quadrant-3 "N/A"
    "Mistral LLM": [0.1, 0.9]
    "Mistral OCR": [0.15, 0.85]
    "PyMuPDF": [0.95, 0.1]
    "python-docx": [0.95, 0.1]
    "BeautifulSoup": [0.95, 0.1]
    "SQLite": [0.95, 0.05]
    "pypdf": [0.95, 0.1]
```

## Directory Layout

```mermaid
graph LR
    subgraph ACRN_Project["acrn_updated/"]
        main[main.py<br/>Orchestrator]
        val[validate.py<br/>Stage 1]
        ing[ingest.py<br/>Stage 2]
        cls[classify.py<br/>Stage 3]
        tax[taxonomy.py<br/>Taxonomy Data]
        ver[verify.py<br/>Rule Verifier]
        pre[preprocess.py<br/>Text Cleaning]
        cac[cache.py<br/>SQLite Cache]
        req[requirements.txt]
        env[.env]
    end

    ACRN_Project --> main
```

## Cost & Performance Flow

```mermaid
flowchart TD
    PDF[PDF Document] --> DEC{Has Text Layer?}
    DEC -->|Yes - 95%| FREE[pymupdf4llm - FREE]
    DEC -->|No - 5%| PAID[Mistral OCR - $0.002/page]
    FREE --> CLASSIFY[Classification]
    PAID --> CLASSIFY
    CLASSIFY --> CACHE{In Cache?}
    CACHE -->|Yes - Re-run| ZERO[$0]
    CACHE -->|No| LLM[Mistral LLM]
    LLM --> PROMPT[System Prompt\nCached ~90% savings]
    LLM --> DOC[Document Text\nBillable]
    PROMPT --> RESULT[Classification Result]
    DOC --> RESULT
    RESULT --> STORE[Store in Cache]
```

## Error Handling Flow

```mermaid
flowchart TD
    FILE[Process File] --> VAL{Validate}
    VAL -->|Fail| SKIP[Skip File\nReport Error]
    VAL -->|Pass| ING{Ingest}
    ING -->|pymupdf4llm fail| FALL[pypdf fallback]
    FALL -->|fails| OCR[Mistral OCR]
    OCR -->|fails| ERROR[RuntimeError\nSkip File]
    ING -->|Success| CL{Classify}
    CL -->|API Failure| RET[Return ClassificationResult\nwith error field]
    CL -->|Success| SAVE[Save Output]
```

## Pipeline State Machine

```mermaid
stateDiagram-v2
    [*] --> Discovered: CLI starts
    Discovered --> Validating: per file
    Validating --> Valid: is_valid=True
    Validating --> Invalid: is_valid=False
    Invalid --> Skipped: print warning
    Valid --> Ingesting: markdown extraction
    Ingesting --> Ingested: markdown ready
    Ingesting --> IngestionFailed: RuntimeError
    IngestionFailed --> Skipped: print error
    Ingested --> Preprocessing: text cleaning
    Preprocessing --> Preprocessed: cleaned text
    Preprocessed --> CacheCheck: lookup hash
    CacheCheck --> CachedHit: result found
    CacheCheck --> CacheMiss: classify needed
    CacheMiss --> Classifying: LLM call
    Classifying --> Classified: result ready
    Classifying --> ClassificationFailed: API error
    ClassificationFailed --> Skipped: error recorded
    CachedHit --> Saving
    Classified --> Saving
    Saving --> Saved: per-file output
    Saved --> [*]: next file or done
```
