# Crowd_Frame

<!-- Project status -->
[![CI](https://img.shields.io/github/actions/workflow/status/Miccighel/Crowd_Frame/ci-pr.yml?branch=master)](https://github.com/Miccighel/Crowd_Frame/actions/workflows/ci-pr.yml)
[![Release](https://img.shields.io/github/v/release/Miccighel/Crowd_Frame)](https://github.com/Miccighel/Crowd_Frame/releases)
[![License](https://img.shields.io/github/license/Miccighel/Crowd_Frame)](LICENSE)
[![Downloads](https://img.shields.io/github/downloads/Miccighel/Crowd_Frame/total)](https://github.com/Miccighel/Crowd_Frame/releases)

<!-- Tech stack -->
![Angular](https://img.shields.io/badge/Angular-22-DD0031?logo=angular&logoColor=white)
![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Node.js 24](https://img.shields.io/badge/Node.js-24-339933?logo=node.js&logoColor=white)
![Yarn 4 (Berry)](https://img.shields.io/badge/Yarn-4%20(Berry)-2C8EBB?logo=yarn&logoColor=white)

<!-- Repo health -->
[![Issues](https://img.shields.io/github/issues/Miccighel/Crowd_Frame)](https://github.com/Miccighel/Crowd_Frame/issues)
[![PRs](https://img.shields.io/github/issues-pr/Miccighel/Crowd_Frame)](https://github.com/Miccighel/Crowd_Frame/pulls)
[![Last commit](https://img.shields.io/github/last-commit/Miccighel/Crowd_Frame)](https://github.com/Miccighel/Crowd_Frame/commits/master)
[![Commit activity](https://img.shields.io/github/commit-activity/m/Miccighel/Crowd_Frame)](https://github.com/Miccighel/Crowd_Frame/graphs/commit-activity)
[![Contributors](https://img.shields.io/github/contributors/Miccighel/Crowd_Frame)](https://github.com/Miccighel/Crowd_Frame/graphs/contributors)

<!-- Env / Docs -->
[![Conda env](https://img.shields.io/badge/conda-environment.yml-44A833?logo=anaconda&logoColor=white)](environment.yml)
[![Requirements](https://img.shields.io/badge/pip-requirements.txt-3775A9?logo=pypi&logoColor=white)](requirements.txt)

<!-- Infra -->
![AWS](https://img.shields.io/badge/Deploy-AWS-232F3E?logo=amazon-aws&logoColor=white)

<!-- Social -->
[![Stars](https://img.shields.io/github/stars/Miccighel/Crowd_Frame?style=social)](https://github.com/Miccighel/Crowd_Frame/stargazers)

![GitHub Contributors Image](https://contrib.rocks/image?repo=Miccighel/Crowd_Frame)

:star: Star us on GitHub — it motivates us a lot!

### A software system that lets you design and deploy diverse types of crowdsourcing tasks.

[![ForTheBadge built-with-science](http://ForTheBadge.com/images/badges/built-with-science.svg)](https://GitHub.com/Miccighel/Crowd_Frame)

## Table of Contents

<ul>
    <li><a href="#prerequisites">Prerequisites</a></li>
    <li><a href="#quickstart">Quickstart</a></li>
    <li><a href="#getting-started">Getting Started</a></li>
    <li><a href="#environment-variables">Environment Variables</a></li>
    <li><a href="#task-configuration">Task Configuration</a></li>
    <li><a href="#admin-dashboard">Admin Dashboard</a></li>
    <li><a href="#hits-allocation">HITs Allocation</a></li>
    <li><a href="#quality-checks">Quality Checks</a></li>
    <li><a href="#local-development">Local Development</a></li>
    <li><a href="#dependency-maintenance">Dependency Maintenance</a></li>
    <li><a href="#task-performing">Task Performing</a></li>
    <li><a href="#task-results">Task Results</a></li>
    <li><a href="#faq--troubleshooting">FAQ & Troubleshooting</a></li>
    <li><a href="#contributing">Contributing</a></li>
    <li><a href="#releases--ci-policy">Release & CI Policy</a></li>
    <li><a href="#original-article">Original Article</a></li>
</ul>

## Prerequisites

- **AWS CLI v2**
- **Node.js 24 LTS** recommended for the Angular frontend
- **Yarn 4** via Corepack
- **Miniconda** (to create the Python 3.13 environment)
- **Docker** *(optional; only if `enable_solver=true`)*

**AWS:** use a profile that can create/use **S3** and **DynamoDB**:

```bash
aws configure --profile your_iam_user
aws sts get-caller-identity --profile your_iam_user
```

## Quickstart

```bash
# 1) Clone and enter the repo
git clone https://github.com/Miccighel/Crowd_Frame.git
cd Crowd_Frame

# 2) Enable Yarn via Corepack and install dependencies
corepack enable
corepack prepare yarn@4.19.0 --activate
yarn install --immutable

# 3) Create and activate the Python env (Python 3.13 is installed here)
conda env create -f environment.yml
conda activate Crowd_Frame

# 4) Prepare env and initialize
cd data
# Create .env as shown below
python init.py

# 5) (Optional) sanity checks
aws --version; node -v; yarn -v; python --version

# 6) Open the deployed task
# https://<deploy_bucket>.s3.<region>.amazonaws.com/<task_name>/<batch_name>/index.html
```

See task examples: [`examples/`](https://github.com/Miccighel/Crowd_Frame/tree/master/examples)

## Getting Started

1. Create an [AWS account](https://aws.amazon.com/).

2. Create a new [IAM user](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_users_create.html) called `your_iam_user`.

3. For quick testing, attach the **AdministratorAccess** policy to `your_iam_user`.  
   *(For production use, replace this with a least-privilege policy.)*

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [{ "Effect": "Allow", "Action": "*", "Resource": "*" }]
   }
   ```

4. Generate an access key pair for `your_iam_user`.

5. Configure an AWS CLI profile and verify it works:

   ```bash
   aws configure --profile your_iam_user
   aws sts get-caller-identity --profile your_iam_user
   ```

6. Credentials file locations:

   - **Windows**: `C:\Users\<your_os_user>\.aws\credentials`
   - **macOS/Linux**: `~/.aws/credentials`

   Example credentials entry:

   ```ini
   [your_iam_user]
   aws_access_key_id=your_key
   aws_secret_access_key=your_secret
   ```

7. Clone the repo and enter it:

   ```bash
   git clone https://github.com/Miccighel/Crowd_Frame.git
   cd Crowd_Frame
   ```

8. Enable Yarn via Corepack and install Node dependencies:

   ```bash
   corepack enable
   corepack prepare yarn@4.19.0 --activate
   yarn install --immutable
   ```

9. Install **Miniconda** (or Anaconda), then create the Python environment:

   ```bash
   conda env create -f environment.yml
   conda activate Crowd_Frame
   ```

10. Move to the `data` folder:

    ```bash
    cd data
    ```

11. Create `data/.env` *(the file must be named exactly `.env`)* and set the required variables:

    ```ini
    mail_contact=your_email_address
    platform=none
    budget_limit=your_usd_budget_limit
    task_name=your_task_name
    batch_name=your_batch_name
    admin_user=your_admin_username
    admin_password=your_admin_password
    server_config=none
    aws_region=your_aws_region
    aws_private_bucket=your_private_bucket_name
    aws_deploy_bucket=your_deploy_bucket_name
    profile_name=your_iam_user
    ```

12. Run the initializer:

    ```bash
    python init.py
    ```

13. This script will:

    - read `data/.env`
    - set up the AWS infrastructure
    - generate an empty task configuration
    - deploy the task to the public bucket

14. Open your task:

    ```
    https://<deploy_bucket>.s3.<region>.amazonaws.com/<task_name>/<batch_name>/index.html
    ```

Crowd_Frame uses AWS services (e.g., S3, DynamoDB, optionally CloudFront) to deploy tasks and store data. Usage may fall within the AWS Free Tier, depending on your account and workload.
You can cap spending via `budget_limit`; when it’s reached, the scripts stop creating new resources/deployments (existing AWS charges may still apply).

## Environment Variables

The following table lists the variables you can set in `your_repo_folder/data/.env`.

|          Variable           | Description                                                                              | Mandatory | Value                                 |
|:---------------------------:|:-----------------------------------------------------------------------------------------|:---------:|:--------------------------------------|
|        `profile_name`       | IAM profile name created in Step 2. Defaults to `default` if unspecified.               |     ❌     | `your_iam_user`                       |
|        `mail_contact`       | Contact email for AWS budget notifications.                                              |     ✅     | Valid email address                   |
|          `platform`         | Deployment platform. Use `none` for manual recruitment.                                 |     ✅     | `none`, `mturk`, `prolific` |
|        `budget_limit`       | Monthly budget cap in USD (e.g., `5.0`).                                                |     ✅     | Positive float                        |
|         `task_name`         | Task identifier.                                                                         |     ✅     | Any string                            |
|         `batch_name`        | Batch identifier.                                                                        |     ✅     | Any string                            |
|         `task_title`        | Custom task title.                                                                       |     ❌     | Any string                            |
|        `batch_prefix`       | Prefix to group/filter multiple batches.                                                 |     ❌     | Any string                            |
|         `admin_user`        | Cognito admin username.                                                                  |     ✅     | 1-128 characters, no spaces            |
|       `admin_password`      | Initial Cognito admin password.                                                          |     ✅     | 12-256 characters, no spaces           |
|         `aws_region`        | AWS region (e.g., `us-east-1`).                                                          |     ✅     | Valid region                          |
|     `aws_private_bucket`    | Private S3 bucket for configuration and data.                                            |     ✅     | Unique string                         |
|     `aws_deploy_bucket`     | Public S3 bucket used to deploy the task.                                                |     ✅     | Unique string                         |
|     `aws_dataset_bucket`    | Optional S3 bucket for additional datasets.                                              |     ❌     | Unique string                         |
|       `server_config`       | Worker logging backend: `aws` (managed), `custom` (your endpoint), or `none` (disabled). |     ✅     | `aws`, `custom`, `none`               |
|       `enable_solver`       | Enable the local HIT solver (automatic allocation). Requires Docker.                     |     ❌     | `true` or `false`                     |
|      `enable_crawling`      | Enable crawling of search results retrieved in-task.                                     |     ❌     | `true` or `false`                     |
|    `prolific_api_token`     | Prolific API token used to create studies via the Researcher API (`platform=prolific`).  |     ❌     | String                                |
|    `prolific_project_id`    | Prolific project ID for new studies. If unset, the user’s `current_project_id` is used.  |     ❌     | String                                |
|  `prolific_completion_code` | Custom Prolific completion code. If unset, a deterministic code based on task/batch is used. |  ❌   | String                                |
|       `ip_info_token`       | Token for `ipinfo.com`.                                                                  |     ❌     | String                                |
|   `ip_geolocation_api_key`  | API key for `ipgeolocation.io`.                                                          |     ❌     | String                                |
|       `ipapi_api_key`       | API key for `ipapi.com`.                                                                 |     ❌     | String                                |
|      `user_stack_token`     | API key for `userstack.com` (user-agent parsing).                                        |     ❌     | String                                |
|       `brave_api_key`       | API key for Brave Search Web API.                                                        |     ❌     | String                                |
|      `google_api_key`       | API key for Google Custom Search JSON API.                                               |     ❌     | String                                |
|         `google_cx`         | Google Programmable Search Engine ID (Custom Search Engine `cx`).                        |     ❌     | String                                |
|     `pubmed_api_key`        | API key for NCBI PubMed eUtils (used to increase rate limits; optional but recommended). |     ❌     | String                                |

### Search Provider API Keys

Crowd_Frame can optionally use external search providers inside the task UI
(Brave Search, Google Custom Search, PubMed).  
All of these integrations are optional: if a key is not configured, that provider
cannot be selected in the Generator (Step 5).

#### Brave Search (`brave_api_key`)

1. Create an account and log into the Brave Search API dashboard.
2. Create an API key for the **Web** search endpoint.
3. Set the key as `brave_api_key` in `data/.env`.

#### Google Custom Search (`google_api_key`, `google_cx`)

1. In the Google Cloud Console, create a project and enable the **Custom Search API**.
2. Under **APIs & Services → Credentials**, create an API key and set it as `google_api_key`.
3. Create a **Programmable Search Engine** (Custom Search Engine) and copy its `cx` identifier.
4. Set this identifier as `google_cx` in `data/.env`.

#### PubMed eUtils (`pubmed_api_key`)

1. Log into **My NCBI** (or create an NCBI account).
2. Generate an **API key** for NCBI E-utilities from your account settings.
3. Set this key as `pubmed_api_key` in `data/.env`. If omitted, PubMed still works,
   but with the default (lower) rate limits.

## Task Configuration

Use the Generator (admin panel) to configure your deployed task:

1. Open the admin panel by adding `/admin` to the task URL, e.g.
   `https://<deploy_bucket>.s3.<region>.amazonaws.com/<task_name>/<batch_name>/admin`
2. Sign in with the Cognito admin account initialized from `data/.env` (`admin_user`, `admin_password`). Login is required both locally and in the deployed app.
3. Click the `Generator` tab.
4. Go through each configuration step and upload the final configuration.

### Administrator Authentication

`init.py` uses the setup AWS profile to create a Cognito Lite user pool, a private
identity pool and a dedicated IAM role. The setup profile needs Cognito provisioning
permissions and IAM role/policy management permissions; these are not granted to
`config-user` or to the frontend. Each task/batch has its own administrator accounts,
identity pool and role. Only members of its `administrators` group receive temporary
AWS credentials. Their role can read existing configurations for reuse in the
Generator, write/delete objects under that task/batch's private bucket prefix and
manage its ACL/Data tables; direct Logger writes stay denied.

The build contains the public Cognito identifiers. Passwords, login tokens and
administrator AWS credentials are not written to the build or browser storage.
The admin session renews credentials while in use and has an explicit logout.
Existing account passwords are preserved when running `init.py` again: changing
`admin_password` in `.env` does not reset them. Changing `admin_user` creates or
reuses another account; it does not revoke other administrators. Manage existing
accounts and reset their passwords through the Cognito console. The old
`Generator/admin.json` login is no longer used.

### Worker Access

New builds use a separate Cognito guest identity pool and IAM role for each
task/batch, both locally and when deployed. Workers do not need an extra login.
`init.py` writes the public pool ID to the environments instead of shared AWS keys.
The SDK renews temporary credentials while the app is in use.

For new batches with a stepper, workers can copy a personal link and use it to
continue from the last saved step on another browser or device before the
original deadline. Keep the link private. Opening it in another tab transfers
saving to that tab. Serve the worker app over HTTPS, or use localhost with the
published task configuration for testing.

In these batches the guest role reads the task files and calls a worker API.
The API grants access to one participation and saves its answers and position
together in the existing ACL/Data tables. A single private resume table is
shared by the installation. Existing batches and conversational tasks use the
previous worker flow. Downloads across batches use the researcher profiles.
Guest credentials are available without proof of participant identity.

`init.py` preserves the existing shared worker user and policy. Rebuild and verify
the apps that still need to run before restricting shared access. If you use an
existing AWS Budgets action, review its targets for the new worker roles.

### Step Overview

1. **Questionnaires** — Create one or more pre/post questionnaires workers complete before or after the task.
2. **Evaluation Dimensions** — Define what each worker will assess for every HIT element.
3. **Task Instructions** — Provide general instructions shown before the task starts.
4. **Evaluation Instructions** — Provide in-task instructions shown while workers perform the task.
5. **Search Engine** — Choose the search provider and (optionally) filter domains from results.
6. **Task Settings** — Configure max tries, time limits (`time_assessment`), and the annotation interface; also **upload the HITs file** for the task.
7. **Worker Checks** — Configure additional checks on workers.

A document has a countdown when the base duration plus its extra time is greater than zero. With **Disable Forms**, assessment inputs lock at zero. Participants can continue if their answers are valid.

The following table details the content of each configuration file.

|              File              |                            Description                             |
|:------------------------------:|:------------------------------------------------------------------:|
|          `hits.json`           |            Contains the whole set of HITs of the task.             |
|     `questionnaires.json`      |     Contains the definition of each questionnaire of the task.     |
|       `dimensions.json`        | Contains the definitions of each evaluation dimension of the task. |
|  `instructions_general.json`   |           Contains the general instructions of the task.           |
| `instructions_evaluation.json` |         Contains the evaluation instructions of the task.          |
|      `search_engine.json`      |      Contains the configuration of the custom search engine.       |
|          `task.json`           |           Contains several general settings of the task.           |
|         `workers.json`         |      Contains settings concerning worker access to the task.       |

> **Note — Blocking & reset:** Crowd_Frame enforces limits via a DynamoDB **ACL**. For testing, use a **high `time_assessment`** to avoid accidental blocks. For batches with personal links, use a new test batch to start from a clean slate. Deleting an ACL record revokes its link and permanently removes the access history. For batches using the previous worker flow, clearing the ACL resets access.

## Admin Dashboard

Open the console by adding `/admin` to your task URL. `init.py` publishes this
entry page for static hosting. Existing deployments can use `?admin=true` until
they are republished.

- **ACL** *(default)* — review current access entries, see who holds which units, and resolve or release entries when needed.
- **Data** — look up a worker’s submissions and open any row to see the full details.
- **Private bucket** — browse the files for the current task/batch and remove items you no longer need.

## HITs Allocation

The HITs for a task must be stored in a special JSON file.
Such a file can be manually uploaded when configuring the task itself.
The file must comply with a special format that satisfies 6 requirements:

1. There must be an array of HITs (also called _units_);
2. Each HIT must have a _unique_ input token attribute;
3. Each HIT must have a _unique_ output token attribute;
4. The number of elements for each HIT must be specified for each HIT;
5. Each element must have an attribute named `id`
6. Each element can have an arbitrary number of attributes.

The following fragment shows a valid configuration of a crowdsourcing task with 1 HIT.

````json
[
    {
        "unit_id": "unit_0",
        "token_input": "ABCDEFGHILM",
        "token_output": "MNOPQRSTUVZ",
        "documents_number": 1,
        "documents": [
            {
                "id": "identifier_1",
                "text": "Lorem ipsum dolor sit amet"
            }
        ]
    }
]
````

Note that:

1. Initially the deploy script creates an empty configuration
2. You can upload the HITs during configuration step 6

### Manual Allocation

HITs can also be built manually.  
Start by choosing an attribute whose values divide the dataset into classes.  
Pools of elements are then created, one per class, and four parameters are defined:

1. total number of elements to allocate,
2. number of elements per HIT,
3. number of elements per class,
4. number of repetitions per element.

Each pool is updated to include the required repetitions. HITs are then built iteratively by sampling elements from each class until a duplicate-free sample is obtained. Selected elements are removed
from the pool once used. The total number of HITs is determined by these parameters.  
The allocation matrix can be serialized for later reference, and the final HITs exported in the required format.

The first algorithm below shows the main allocation procedure, while the second details the `singleHIT(...)` sub-procedure used to sample a set of unique elements.  
If $n$ elements must be allocated into HITs of $k$ positions, each repeated $p$ times, the total number of HITs is:

$m = \frac{n \cdot p}{k}$

```pseudo
Algorithm: Allocate dataset into HITs

elementsFiltered ← filterElements(attribute, valuesChosen)
classes ← valuesChosen
pools ← List()

for class in classes do
    elementsClass ← findElements(elementsFiltered, class)
    pool ← unique(elementsClass)
    pools.append(pool)
end for

totalElements ← len(elementsFiltered)
classElementsNumber ← len(classes)
hitElementsNumber ← k
repetitionsElement ← p

for pool in pools do
    pool ← extendPool(repetitionsElement)
end for

poolsDict ← mergePools(pools, classes)
hits ← List()

for index in range((totalElements * repetitionsElement) / hitElementsNumber) do
    hitSample ← singleHit(poolsMerged)
    hitSample ← shuffle(hitSample)
    hits.append(hitSample)
end for

hits.serialize(pathAssignments)
hitsFinal ← List()

for hit in hits do
    index ← index(hit)
    unitId ← concat("unit_", index)
    tokenInput ← randomString(11)
    tokenOutput ← randomString(11)
    hitObject ← BuildJSON(unitId, tokenInput, tokenOutput, hitElementsNumber)

    for indexElem in range(hitElementsNumber) do
        hitObject["documents"] ← hits[indexElem]
    end for

    hitsFinal.append(hitObject)
end for

hitsFinal.serialize(pathHits)
```

```pseudo
Algorithm: singleHIT (sample without duplicates)

containsDuplicates ← True
while containsDuplicates do
    sample ← List()

    for class in classes do
        for indexClass in range(classElementsNumber) do
            element ← random(poolsDict[class])
            sample.append(element)
        end for
    end for

    if checkDuplicates(sample) == False then
        containsDuplicates ← False
    end if
end while

for s in sample do
    for c in classes do
        if s ∈ pool[c] then
            pool[c].remove(s)
        end if
    end for
end for

return sample
```

### Automatic Allocation

#### In the Generator

1. Start Docker with Compose, set `enable_solver=true` in `data/.env` and run `python init.py` from the `data` folder. This starts the solver version specified in `data/docker/docker-compose.yml`. [Environment Variables](#environment-variables)
2. Run `yarn serve` from the project root, open `/admin` and select **Generator**. Angular forwards requests to the solver. In **Task Settings**, select **Choose a document file** and load a nonempty JSON array of documents. Give each document a unique, nonempty string in its `id` field. Use string values for the attributes you want to use as categories. [Local Development](#local-development)
3. Set **Minimum HITs per document**. Select the attributes to use as categories. Each selected category can have up to six values and must have the same number of documents for each value. Set **Documents per value per HIT** to the number of documents from each value to put in one HIT. For example, if `topic` has the values `science` and `culture`, set **Documents per value per HIT** to `2` to put two documents from each topic in a HIT of four documents.
4. Select **Validate category quotas**. Each selected category must give the same total number of documents per HIT. **Number of HITs** is the number of HITs to create. The Generator suggests a minimum by dividing the document count times the minimum repetitions by the HIT size and rounding up. The solver still needs to find an allocation that meets all the selected quotas.
5. Select **Send request to the solver**. The Generator waits up to two minutes and keeps the previous HITs if the solver fails or returns an invalid allocation. Review the new HITs in **Task Settings**, then select **Upload configuration** in **Summary**.

#### Solver from the Terminal

Use Docker with Compose, `curl` and Python 3. Compose uses the solver image specified in [docker-compose.yml](data/docker/docker-compose.yml). [Solver on Docker Hub](https://hub.docker.com/r/miccighel/crowd_frame-solver)

1. From the project root, start the solver with Docker Compose.

   ```bash
   docker compose -f data/docker/docker-compose.yml up -d --wait
   ```

2. In a working folder, save your original documents as `documents.json`. Give each document a unique, nonempty string `id`.

   ```json
   [
       {"id": "D1", "topic": "science", "text": "First science document"},
       {"id": "D2", "topic": "science", "text": "Second science document"},
       {"id": "D3", "topic": "culture", "text": "First culture document"},
       {"id": "D4", "topic": "culture", "text": "Second culture document"}
   ]
   ```

3. Save the solver input as `request.json` in the same folder. Use the same document IDs in `items`. Each entry in `workers` represents one HIT to create. Here, `worker_assignments: 1` assigns one document from each topic to every HIT, and `min_item_repetitions: 1` requires each document to appear at least once.

   ```json
   {
       "id": "example",
       "min_item_repetitions": 1,
       "min_item_quality_level": 0,
       "categories": [
           {"id": "topic", "levels": ["science", "culture"], "worker_assignments": 1}
       ],
       "properties": [
           {"id": "p1", "levels": ["l1"], "item_assignments": 1}
       ],
       "items": [
           {"id": "D1", "categories": [{"id": "topic", "level": "science"}]},
           {"id": "D2", "categories": [{"id": "topic", "level": "science"}]},
           {"id": "D3", "categories": [{"id": "topic", "level": "culture"}]},
           {"id": "D4", "categories": [{"id": "topic", "level": "culture"}]}
       ],
       "workers": [
           {"id": "W0", "expertise": 0, "properties": [{"id": "p1", "level": "l1"}]},
           {"id": "W1", "expertise": 0, "properties": [{"id": "p1", "level": "l1"}]}
       ]
   }
   ```

   If you select several categories, each one must give the same total number of documents per HIT. You can keep `p1`, `l1` and `expertise: 0` when all HITs have the same worker requirements.

4. Send the request and copy `task_id` from the response. If the solver returns HTTP 422, read `reason` and any `additional_info` in the response.

   ```bash
   curl --fail-with-body -sS -H 'Content-Type: application/json' \
       --data-binary @request.json http://127.0.0.1:18080/runner/BSA
   ```

   If you need to repeat the run, save the `seed` from the response and append `?seed=SEED` to the submit URL with the same request file.

5. Replace `TASK_ID` with the returned value. Check the status again until `finished` is `true`, then download the solution.

   ```bash
   task_id="TASK_ID"
   curl -fsS "http://127.0.0.1:18080/running/$task_id"
   ```

   ```bash
   curl -fsS "http://127.0.0.1:18080/solution/$task_id" -o solution.json
   ```

6. Convert the solution to `hits.json` in the same folder. The solution lists document IDs in `solution.Workers[].Assignments`. Look up each ID in the original documents to keep the text and all other fields. The example checks that the solver finished and reported zero violations.

   ```bash
   python - <<'PYTHON'
   import json
   import secrets
   import string
   from pathlib import Path

   documents = json.loads(Path("documents.json").read_text(encoding="utf-8"))
   documents_by_id = {document["id"]: document for document in documents}
   solution = json.loads(Path("solution.json").read_text(encoding="utf-8"))
   if solution.get("finished") is not True or solution.get("cost", {}).get("violations") != 0:
       raise SystemExit("The solver did not return a valid allocation.")

   tokens = set()

   def new_token():
       while True:
           token = "".join(secrets.choice(string.ascii_uppercase) for _ in range(11))
           if token not in tokens:
               tokens.add(token)
               return token

   hits = []
   for index, worker in enumerate(solution["solution"]["Workers"]):
       assigned_documents = [documents_by_id[item_id] for item_id in worker["Assignments"]]
       hits.append({
           "unit_id": f"unit_{index}",
           "token_input": new_token(),
           "token_output": new_token(),
           "documents_number": len(assigned_documents),
           "documents": assigned_documents,
       })

   Path("hits.json").write_text(json.dumps(hits, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")
   PYTHON
   ```

7. Review the HIT count, category quotas and document repetitions in `hits.json`. Copy the file to `data/build/task/` before running `init.py` for the batch. [Manual Configuration](#manual-configuration)

## Quality Checks

Crowd_Frame supports **custom quality checks** per evaluation dimension (enable them in the configuration). Implement your logic in the static method `performGoldCheck` in `data/build/skeleton/goldChecker.ts`.

Quality checks run **only** on elements marked as gold. Mark an element by **prefixing its `id` with `GOLD`**. In the example below, the second document in a HIT is marked for the check.

The snippet below shows the **default checker** generated by the initializer. `goldConfiguration` is an array where each entry includes the gold `document`, the worker `answers` for dimensions with checks enabled, and optional `notes`. Write your control between the two comment blocks; return one boolean per gold element (`true` = pass, `false` = fail).

> Note: with strict TypeScript checks enabled (`noUnusedLocals` / `noUnusedParameters`), the generated stub includes a small no-op helper (`markAsUsed`) to avoid TS6133 while placeholders are still unused. You can remove the call once your implementation uses all variables/parameters.

````json
[
  {
    "unit_id": "unit_0",
    "token_input": "ABCDEFGHILM",
    "token_output": "MNOPQRSTUVZ",
    "documents_number": 2,
    "documents": [
      {
        "id": "identifier_1",
        "text": "..."
      },
      {
        "id": "GOLD-identifier",
        "text": "..."
      }
      /* Gold element */
    ]
  }
]
````

````typescript
export class GoldChecker {

  private static markAsUsed(...values: unknown[]): void {
    void values;
  }

  static performGoldCheck(goldConfiguration : Array<Object>, taskType = null) {

    let goldChecks = new Array<boolean>()

    /* If there are no gold elements there is nothing to be checked */
    if(goldConfiguration.length<=0) {
      goldChecks.push(true)
      return goldChecks
    }

    for (let goldElement of goldConfiguration) {

      /* Element attributes */
      let document = goldElement["document"]
      /* Worker's answers for each gold dimensions */
      let answers = goldElement["answers"]
      /* Worker's notes*/
      let notes = goldElement["notes"]

      GoldChecker.markAsUsed(taskType, document, answers, notes);

      let goldCheck = true

      /* CONTROL IMPLEMENTATION STARTS HERE */
      /* Write your code; the check for the current element holds if goldCheck remains set to true */

      /* CONTROL IMPLEMENTATION ENDS HERE */
      /* Push goldCheck inside goldChecks array for the current gold element */
      goldChecks.push(goldCheck)

    }

    return goldChecks

  }
}

````

## Local Development

1. Install the dependencies and prepare a test batch using the [Quickstart](#quickstart). Keep its generated environment and skeleton files under `data/build/`.
2. From the repository root, choose the command for the configuration you want to use.

   | Configuration | English | Italian |
   |:--------------|:--------|:--------|
   | JSON files in `data/build/task/` | `yarn serve:local` | `yarn serve:local:it` |
   | Published configuration on S3 | `yarn serve` | `yarn serve:it` |

   For local JSON, put your files in `data/build/task/` before starting Angular. The command checks for missing or invalid JSON files. After an edit, wait for Angular to rebuild and reload the task. The S3 commands use the `configuration_local: false` setting generated by `init.py`.
3. Open the URL printed by Angular to view the task. When you need the dashboard or the Generator, open `/admin` and sign in with the batch's Cognito administrator account. [Administrator Authentication](#administrator-authentication)

### Test the Backend

The worker page uses the AWS settings from `data/build/environments/environment.ts` for access, assignments and saves. In batches with personal links, the worker API reads `hits.json`, `task.json` and `workers.json` from the private S3 bucket even when the local app reads its JSON files from disk. To test changes to those files end to end, rerun `init.py` for the test batch. If you make the changes in the Generator, use **Upload configuration** to publish them to S3. [Task Configuration](#task-configuration)

To test resume, use a test batch that supports personal links and open the worker page on `http://localhost:4200` or `http://127.0.0.1:4200`. Start an attempt, save some progress and use **Copy personal link**. Open the link in another browser on the same computer to check that the attempt resumes from the saved step. [Worker Access](#worker-access)

Keep generated files and credentials outside version control.

### Update Translations

Run these commands from the repository root with the `Crowd_Frame` environment active. Update the catalogs when you change interface text or update a dependency that supplies its own messages. Use `i18n` in Angular templates and `$localize` for interface text in TypeScript.

1. Extract the current English messages and update the Italian catalog.

   ```bash
   yarn translate
   python scripts/update_translations.py
   ```

2. Fill in the empty `<target>` elements in `src/locale/messages.it.xlf`. The script leaves these empty for new messages and for translations that need review after a change. Keep the placeholder IDs in the Italian text.
3. Check the catalog and build the Italian app. Review and commit both catalog files.

   ```bash
   python scripts/update_translations.py --check
   yarn ng build --configuration production-it
   ```

`init.py` checks the saved catalog before an Italian deployment and uses it for the build.

## Dependency Maintenance

Crowd_Frame uses separate dependency stacks for the Angular frontend and the Python tooling. Review dependencies periodically, especially before preparing a release.

### Frontend Dependencies

The frontend uses **Yarn 4 (Berry)**. Use Yarn commands rather than npm commands so that `yarn.lock` and the package manager configuration remain consistent.

```bash
corepack enable
corepack prepare yarn@4.19.0 --activate
yarn install --immutable
yarn npm audit --all --recursive
yarn up -i
```

Apply major frontend upgrades one package at a time, then test the application:

```bash
yarn ng build
yarn ng serve
```

Avoid npm commands in the frontend. They may generate a `package-lock.json` or trigger npm peer-resolution conflicts.

### Python Dependencies

Python dependencies are pinned in `requirements.txt`, which is generated from `requirements.in` with `pip-compile`. Do not edit `requirements.txt` manually.

Check the pinned dependencies for known vulnerabilities:

```bash
conda activate Crowd_Frame

python -m pip install --upgrade pip pip-tools pip-audit
pip-audit -r requirements.txt
```

For targeted security updates, update only the affected package and regenerate the lockfile:

```bash
pip-compile --upgrade-package package-name --output-file=requirements.txt requirements.in
python -m pip install -r requirements.txt
pip-audit -r requirements.txt
```

If a broader refresh is needed, regenerate the full lockfile:

```bash
pip-compile --upgrade --output-file=requirements.txt requirements.in
python -m pip install -r requirements.txt
pip-audit -r requirements.txt
```

### Release Checks

Before tagging a release, run at least:

```bash
yarn install --immutable
yarn ng build
pip-audit -r requirements.txt
git status --short
```

Commit dependency updates separately from feature changes whenever possible.

## Task Performing

To publish a task, choose how you will recruit workers: via a supported platform or **manually**. The publishing steps vary by option. Pick one of the subsections below and follow its instructions.

Supported platforms: **mturk**, **prolific**, or **none** (manual recruitment).

### Manual Recruitment

To recruit workers manually (no platform integration):

1. Set `platform = none` in `data/.env`.
2. (Optional) Generate and assign each worker an identifier, e.g., `randomWorkerId`.
3. Append the identifier to the task URL as a GET parameter (exact casing `workerId`):  
   `?workerId=randomWorkerId`
4. Share the full link with each worker (example):  
   `https://<deploy_bucket>.s3.<region>.amazonaws.com/<task_name>/<batch_name>/index.html?workerId=randomWorkerId`
5. Wait for completion.

**Note:** Steps 2–3 are optional. If you share the base URL **without** `workerId`, Crowd_Frame generates one on first access.

---

### Amazon Mechanical Turk

To recruit via MTurk:

1. Set `platform = mturk` in `data/.env`.
2. In MTurk, create the task and set its general parameters and **criteria**.
3. Go to the build output for MTurk:  
   `data/build/mturk/`
4. Copy the wrapper HTML:  
   `data/build/mturk/index.html`
5. Paste it into the MTurk **Design Layout** box.
6. Preview and save the task project.
7. Publish the task and upload the tokens file:  
   `data/build/mturk/tokens.csv`  
   *(Client-side validation will only enable **Submit** when a pasted token matches.)*
8. Review submission statuses in the **Manage** tab.

> **Security:** Keep `data/build/mturk/tokens.csv` private. It is used for submission validation.

---

### Prolific

To recruit via Prolific:

1. **Enable Prolific in Crowd_Frame**

   In `data/.env`:

   - `platform = prolific`
   - (optional) `prolific_api_token` – Prolific Researcher API token. If set, the init script can auto-create a draft study.
   - (optional) `prolific_project_id` – Prolific project where the study is created. If unset, the user’s `current_project_id` is used.
   - (optional) `prolific_completion_code` – Explicit completion code. If unset, Crowd_Frame uses a deterministic `<TASK_NAME>_<BATCH_NAME>_OK`.

2. **If `prolific_api_token` is set (API mode)**

   - On first deploy, the init script:
     - Looks for a study with `internal_name = "<task_name>_<batch_name>"`.
     - If it exists → logs it and **does not modify** it.
     - If it does **not** exist → creates a **draft** study in the chosen project with:
       - External link pointing to  
         `https://<deploy_bucket>.s3.<region>.amazonaws.com/<task_name>/<batch_name>/index.html?...`
       - URL parameters storing Prolific IDs.
       - Description taken from the general instructions config.
       - A `COMPLETED` completion code (from `prolific_completion_code` or the auto-generated one).
   - Then open the draft in Prolific, configure audience and cost, and publish as usual.

3. **If you do *not* use the API**

   - Create the study manually in Prolific:
     - Set the internal study name to `<task_name>_<batch_name>` so the download script can match the study to its batch.
     - Data collection → **External study link**:
       ```text
       https://<deploy_bucket>.s3.<region>.amazonaws.com/<task_name>/<batch_name>/index.html?workerID={{PROLIFIC_PID}}&platform=prolific
       ```
     - Enable **URL parameters** so `PROLIFIC_PID` is passed as `workerID`.
     - Configure completion redirect to:
       ```text
       https://app.prolific.com/submissions/complete?cc=<COMPLETION_CODE>
       ```
       using the same `<COMPLETION_CODE>` value as `prolific_completion_code` (or the auto-generated one printed by the init script).
   - Set audience, places, and cost as you normally would in Prolific.


## Task Results

Use the download script to fetch all results for a deployed task.

### Steps

1. Go to the project root:
   ```bash
   cd ~/path/to/project
   ```
2. Enter the `data` folder:
   ```bash
   cd data
   ```
3. Run the downloader:
   ```bash
   python download.py
   ```

The script will:

- download per-worker snapshots of raw data;
- refine raw data into tabular files;
- save the deployed task configuration;
- generate support files with worker IP and user-agent attributes;
- (if `enable_crawling=true`) crawl pages retrieved by the in-task search engine.

All outputs are stored under:

```
data/result/<task_name>/
```

where `<task_name>` matches your environment variable. The folder is created if it does not exist.

|   Folder    | Description                                                                                            |
|:-----------:|:-------------------------------------------------------------------------------------------------------|
|   `Data`    | Per-worker snapshots of raw data.                                                                      |
| `Dataframe` | Tabular, analysis-ready files derived from raw data.                                                   |
| `Resources` | Two support files per worker with IP and user-agent attributes.                                        |
|   `Task`    | Backup of the task configuration.                                                                      |
| `Crawling`  | Source and metadata for pages retrieved by the in-task search engine (created only if crawling is on). |

> **Privacy:** IP and user-agent data in `Resources` may be personal data. Handle according to your organization’s policies and applicable laws (for example GDPR).

---

### `result/Task`

The `Task` folder contains a backup of the task configuration.

---

### `result/Data`

The `Data` folder stores one JSON file per worker for the task. Its **top level is an array** of snapshots from the worker's downloaded batches.
The filename uses the worker identifier when it forms a portable, available name. A name with a stable suffix is used when needed.
The `source_*` attributes reference the originating DynamoDB tables and the actual local snapshot path.

````json
[
    {
        "source_path": "result/Your_Task/Data/ABEFLAGYVQ7IN4.json",
        "source_data": "Crowd_Frame-Your-Task_Your-Batch_Data",
        "source_acl": "Crowd_Frame-Your-Task_Your-Batch_ACL",
        "source_log": "Crowd_Frame-Your-Task_Your-Batch_Logger",
        "task": {
            "...": "..."
        },
        "worker": {
            "id": "ABEFLAGYVQ7IN4"
        },
        "ip": {
            "...": "..."
        },
        "uag": {
            "...": "..."
        },
        "checks": [
            "..."
        ],
        "questionnaires_answers": [
            "..."
        ],
        "documents_answers": [
            "..."
        ],
        "comments": [
            "..."
        ],
        "logs": [
            "..."
        ],
        "questionnaires": {
            "...": "..."
        },
        "documents": {
            "...": "..."
        },
        "dimensions": {
            "...": "..."
        }
    }
]
````

---

### `result/Resources`

The `Resources` folder contains **two JSON files per worker**. Their names share the base name of the worker snapshot.
For worker `ABEFLAGYVQ7IN4`, these are `ABEFLAGYVQ7IN4_ip.json` and `ABEFLAGYVQ7IN4_uag.json`.

- `<worker>_ip.json`: reverse-lookup of IPs (geolocation, provider, headers).
- `<worker>_uag.json`: parsed user-agent details (browser/OS/device).

Examples (subset):

````json
{
    "203.0.113.42": {
        "country_name": "Kenya",
        "country_code_iso2": "KE",
        "region_name": "Nairobi",
        "timezone_name": "Africa/Nairobi",
        "provider_name": "Example ISP",
        "content_type": "text/html; charset=utf-8",
        "status_code": 200
    }
}
````

````json
{
    "Mozilla/5.0 (Linux; Android 11; ... )": {
        "browser_name": "Chrome",
        "browser_version": "115.0",
        "os_family": "Android",
        "device_brand": "Samsung",
        "device_type": "mobile",
        "device_max_touch_points": 5,
        "ua_type": "mobile-browser"
    }
}
````

### `result/Crawling`

The `Crawling` folder stores captures of the web pages retrieved by the in-task search engine.  
Crawling is **optional** and is enabled via the `enable_crawling` environment variable.

#### Workflow

1. The download script creates two subfolders: `Metadata/` and `Source/`.
2. Each retrieved page is assigned a UUID (for example `59c0f70f-c5a6-45ec-ac90-b609e2cc66d7`).
3. The script attempts to download the page source. If successful, the raw content is saved to `Source/<UUID>_source.<ext>` (the extension depends on the content type).
4. Metadata for each fetch is written to `Metadata/<UUID>_metadata.json` (always; success or failure).

#### Directory layout

```
result/
└─ Crawling/
   ├─ Metadata/
   │  ├─ 59c0f70f-c5a6-45ec-ac90-b609e2cc66d7_metadata.json
   │  └─ ...
   └─ Source/
      ├─ 59c0f70f-c5a6-45ec-ac90-b609e2cc66d7_source.html
      └─ ...
```

#### Metadata contents

Each `<UUID>_metadata.json` includes, at minimum:

- `response_uuid`, `response_url`, `response_timestamp`
- `response_status_code`, `response_error_code` (if any)
- `response_content_type`, `response_content_length`, `response_encoding`
- `response_source_path`, `response_metadata_path`
- a `data` object with selected response headers

#### Example

````json
{
    "attributes": {
        "response_uuid": "59c0f70f-c5a6-45ec-ac90-b609e2cc66d7",
        "response_url": "...",
        "response_timestamp": "...",
        "response_error_code": null,
        "response_source_path": "...",
        "response_metadata_path": "...",
        "response_status_code": 200,
        "response_encoding": "utf-8",
        "response_content_length": 125965,
        "response_content_type": "text/html; charset=utf-8"
    },
    "data": {
        "date": "Wed, 08 Jun 2022 22:33:12 GMT",
        "content_type": "text/html; charset=utf-8",
        "content_length": "125965",
        "...": "..."
    }
}
````

**Notes**

- Non-HTML resources (PDF, images) are saved with the appropriate extension. Metadata is still JSON.
- If crawling is disabled, the `Crawling/` directory is not created.

---

### `result/Dataframe`

The `Dataframe` folder contains a refined, tabular view of each worker snapshot.  
Data are loaded into **DataFrames** (2-D tables with labeled rows and columns) and exported as CSV files. The number of exported files (up to about 10) depends on your configuration.

Granularity varies by file. For example, `workers_urls` has one row per result returned by the search engine for each query and element and try. `workers_answers` has one row per element and try with the values
for the evaluation dimensions. Use care when interpreting each file’s grain.

The following fragments show (i) a sample access-control snapshot for a single worker and (ii) two answer rows for two elements of an assigned HIT.

```csv
worker_id,paid,task_id,batch_name,unit_id,try_last,try_current,action,time_submit,time_submit_parsed,doc_index,doc_id,doc_fact_check_ground_truth_label,doc_fact_check_ground_truth_value,doc_fact_check_source,doc_speaker_name,doc_speaker_party,doc_statement_date,doc_statement_description,doc_statement_text,doc_truthfulness_value,doc_accesses,doc_time_elapsed,doc_time_start,doc_time_end,global_outcome,global_form_validity,gold_checks,time_spent_check,time_check_amount
ABEFLAGYVQ7IN4,False,Task-Sample,Batch-Sample,unit_1,1,1,Next,"Wed, 09 Nov 2022 10:19:16 GMT",2022-11-09 10:19:16 00:00,0.0,conservative-activist-steve-lonegan-claims-social-,false,1,Politifact,Steve Lonegan,REP,2022-07-12,"stated on October 1, 2011 in an interview on News 12 New Jersey's Power & Politics show:","Today, the Social Security system is broke.",10,1,2.1,1667989144,1667989146.1,False,False,False,False,False
ABEFLAGYVQ7IN4,False,Task-Sample,Batch-Sample,unit_1,1,1,Next,"Wed, 09 Nov 2022 10:19:25 GMT",2022-11-09 10:19:25 00:00,1,yes-tax-break-ron-johnson-pushed-2017-has-benefite,true,5,Politifact,Democratic Party of Wisconsin,DEM,2022-04-29,"stated on April 29, 2022 in News release:","The tax carve out (Ron) Johnson spearheaded overwhelmingly benefited the wealthiest, over small businesses.",100,1,10.27,1667989146.1,1667989156.37,False,False,False,False,False
```

**Rules of thumb** (keep in mind when analyzing):

1. Use `paid` for the assignment flag and `global_outcome` for the outcome of an individual attempt. [Attempts and Outcomes](#attempts-and-outcomes)
2. `batch_name` appears in some files. Analyze results per batch when needed.
3. `try_current` and `try_last` (where present) split data by attempts. `try_last` marks the most recent. Account for multiple tries per worker.
4. `action` (when present) is one of `Back`, `Next`, `Finish`. Only `Next` and `Finish` rows reflect the latest answer for an element.
5. `index_selected` (in `workers_urls`) marks results the worker clicked (`-1` means not selected). A value of `4` means three results had already been selected, `7` means six, and so on.
6. `type` (in `workers_logs`) identifies the log record type. Logs are globally time-sorted.
7. `workers_acl` holds useful worker-level info. Join to other files on `worker_id`.
8. `workers_urls` lists all retrieved results. `workers_crawling` contains crawling info. Join them on `response_uuid`.
9. `workers_dimensions_selection` shows the time order in which answers were chosen. Rows for one worker can be interleaved with others if multiple workers act concurrently.
10. `workers_comments` contains final comments. It is optional, so it may be empty.

**Produced files** (may vary by configuration):

|                Dataframe                |                   Description                    |
|:---------------------------------------:|:------------------------------------------------:|
|            `workers_acl.csv`            | Snapshots of raw access/control data per worker. |
|       `workers_ip_addresses.csv`        |        IP address information per worker.        |
|        `workers_user_agents.csv`        |    Parsed user-agent information per worker.     |
|          `workers_answers.csv`          |        Answers per evaluation dimension.         |
|         `workers_documents.csv`         |       Elements evaluated during the task.        |
|       `workers_questionnaire.csv`       |              Questionnaire answers.              |
|   `workers_dimensions_selection.csv`    |     Temporal order of dimension selections.      |
|           `workers_notes.csv`           |          Text annotations from workers.          |
|           `workers_urls.csv`            |      Search queries and retrieved results.       |
|         `workers_crawling.csv`          |          Data about crawled web pages.           |
|           `workers_logs.csv`            |     Logger events produced during the task.      |
|         `workers_comments.csv`          |           Final comments from workers.           |
|        `workers_mturk_data.csv`         |         MTurk worker/assignment exports.         |
|    `workers_prolific_study_data.csv`    |        Prolific study/submission exports.        |
| `workers_prolific_demographic_data.csv` |          Prolific worker demographics.           |

The MTurk report uses the task link from each HIT to match the selected batches and includes the approved assignments.

Join the two Prolific CSV files on `study_id` and `submission_id`. Both include `task_name` and `batch_name` for filtering. The column headers are kept even when some fields have no values in the export.

Both Prolific reports use `submission_completion_code` for the code entered by the participant.
The study report stores the configured codes as a JSON array in `study_completion_codes` and the way Prolific collects the participant ID in `study_prolific_id_option`.

Each download with `prolific_api_token` configured refreshes both Prolific reports for the selected batches. When the token is unavailable, the downloader can reuse saved reports that match the selected studies and current columns.

#### Attempts and Outcomes

1. Use `worker_id`, `task_name`, `batch_name` and `unit_id` to match assignments to answers.
2. Use `try_current` to group saved answers by attempt. Where present, `try_last` gives the latest attempt recorded in the snapshot.
3. A worker can save answers to the same document several times in one attempt. Use `action` to see how each row was saved and `time_submit_parsed` to see the order.
4. To verify the outcome of an attempt, match its number to `checks[].serialization.info.try` in the worker snapshot and read `checks[].serialization.checks.globalOutcome`.
5. In `workers_urls.csv`, `index_selected` is the recorded selection order starting at `0`. A value of `-1` means the result has no recorded selection. In `workers_dimensions_selection.csv`, use `selection_timestamp_parsed` to inspect the order of dimension selections.

`paid` is the assignment flag from the ACL. Crowd_Frame sets it when the worker finishes the assignment successfully. All exported rows for the assignment share that flag. In `workers_answers.csv`, `global_outcome` gives the saved outcome of the specific attempt. A missing flag or outcome is exported as an empty cell. Use the platform reports to check submission approval.

This excerpt shows two saves for the same document in one attempt.

```csv
worker_id,task_name,batch_name,unit_id,try_current,action,document_id,truthfulness_value,time_submit_parsed
worker01,Science-Demo,Pilot-1,unit_0,1,Back,D2,2,2026-03-19 10:00:00
worker01,Science-Demo,Pilot-1,unit_0,1,Finish,D2,6,2026-03-19 10:03:00
```

#### Platform Reports

The MTurk report matches each HIT to a selected batch using the task link in the published MTurk page. It includes approved assignments.

Join the two Prolific CSVs on `study_id` and `submission_id`. Both have `task_name` and `batch_name` for filtering and `submission_completion_code` for the code used by the participant. The study report includes the configured codes as a JSON array in `study_completion_codes` and the participant ID collection method in `study_prolific_id_option`. The reports retain their column headers when individual fields are empty.

With `prolific_api_token` configured, the downloader fetches the two reports for the selected Prolific batches. Without the token, it can reuse the saved reports if both match the studies and have the expected columns. A download without Prolific batches keeps any saved Prolific reports. [Prolific Settings](#prolific-settings)

## FAQ & Troubleshooting

### FAQ

- **Paths with special characters**  
  Avoid special characters in project paths (for example `º`). Some tools (CLI, Docker, Python) may fail to resolve these paths reliably.

- **VS Code and working directory**  
  VS Code terminals and tasks can start in the wrong working directory. Run scripts from an external shell (Terminal, PowerShell, cmd) at the repo root (or the expected subfolder), or set:
  `File > Preferences > Settings > terminal.integrated.cwd`.

- **`.env` filename**  
  The file must be named exactly `.env` (not `.env.txt`).  
  On **Windows**, enable “File name extensions” in Explorer; on **macOS**, use “Get Info” to verify the name.


- **Use Yarn, not npm**  
  The frontend uses Yarn 4. Use `yarn install`, `yarn up`, and `yarn ng ...` commands instead of npm commands to avoid generating a `package-lock.json` or triggering npm peer-resolution conflicts.

- **Wrong Node.js version during Angular build**  
  If the Angular CLI reports an unsupported Node.js version even though the active shell uses the correct one, check which `node` and `yarn` binaries are being used. The build script may be resolving a global Yarn binary instead of the Corepack/Yarn binary from the active Node.js installation.

  ```bash
  node -v
  which node
  yarn -v
  which yarn
  yarn node -v
  ```

  With `nvm`, select the supported Node.js version before running deployment scripts:

  ```bash
  nvm use 24.22.3
  corepack enable
  corepack prepare yarn@4.19.0 --activate
  export PATH="$HOME/.nvm/versions/node/v24.22.3/bin:$PATH"
  ```

- **Toloka support**  
  Toloka integration has been removed from Crowd_Frame (the `toloka-kit` dependency and the Toloka build/download helpers are no longer part of the project).

- **How do I reset a task that is blocked or unresponsive?**  
  If workers cannot continue or the admin panel will not accept changes, you can restore a clean state by deleting the task’s records from the DynamoDB tables: `*_ACL`, `*_Data`, `*_Logger`. This unlocks
  the task so you can reconfigure or redeploy.

  > **Warning:** Deleting these records is irreversible and permanently erases progress and submissions. Do this only if you intend to restart from scratch.

### Known Issues

- **Docker on Windows (`pypiwin32` error)**: on certain Windows-based Python distributions, the `docker` package triggers the following exception because the `pypiwin32` dependency fails to run its
  post-install script:
  ```
  NameError: name 'NpipeHTTPAdapter' is not defined. Install pypiwin32 package to enable npipe:// support
  ```
  To fix this, run the following command from an elevated command prompt:
  ```bash
  python your_python_folder/Scripts/pywin32_postinstall.py -install
  ```

## Contributing

Any contributions you make are **greatly appreciated**.

1. Fork the Project
2. Create your Feature Branch (`git checkout -b feature/dev-branch`)
3. Commit your Changes (`git commit -m 'Add some Feature'`)
4. Push to the Branch (`git push origin feature/dev-branch`)
5. Open a Pull Request

## Releases & CI Policy

- **Source-only releases** — tagged versions publish the repository source as GitHub Releases; no prebuilt `dist/` is shipped.
- **CI scope** — CI runs on **pull requests**:
  - `quality`: type-check (no emit) and lint
  - `build`: Angular production build (runs only if `quality` passes)
- **Rationale** — builds depend on user-provided environment and platform settings (AWS buckets, base href, etc.), so prebuilt bundles are not portable.


## Original Article

This software was presented at the Fifteenth ACM International Conference on Web Search and Data Mining (**WSDM 2022**).  
If you use Crowd_Frame in your research, please cite the paper below. A repository-level citation file (**`CITATION.cff`**) is included, so you can also use GitHub’s **Cite this repository** button to
export in multiple formats.

**DOI:** https://doi.org/10.1145/3488560.3502182

### BibTeX

```bibtex
@inproceedings{conference-paper-wsdm2022,
  author    = {Soprano, Michael and Roitero, Kevin and Bombassei De Bona, Francesco and Mizzaro, Stefano},
  title     = {Crowd_Frame: A Simple and Complete Framework to Deploy Complex Crowdsourcing Tasks Off-the-Shelf},
  booktitle = {Proceedings of the Fifteenth ACM International Conference on Web Search and Data Mining},
  series    = {WSDM '22},
  year      = {2022},
  pages     = {1605--1608},
  publisher = {Association for Computing Machinery},
  address   = {New York, NY, USA},
  doi       = {10.1145/3488560.3502182},
  url       = {https://doi.org/10.1145/3488560.3502182},
  isbn      = {9781450391320},
  keywords  = {framework, crowdsourcing, user behavior}
}
```

### Plain-text citation

Soprano, M., Roitero, K., Bombassei De Bona, F., & Mizzaro, S. (2022). *Crowd_Frame: A Simple and Complete Framework to Deploy Complex Crowdsourcing Tasks Off-the-Shelf*. In **Proceedings of the
Fifteenth ACM International Conference on Web Search and Data Mining (WSDM ’22)** (pp. 1605–1608). Association for Computing Machinery. https://doi.org/10.1145/3488560.3502182
