# Crowd_Frame

A software system that allows you to easily design and deploy diverse types of crowdsourcing tasks.

See the [changelog](CHANGELOG.md) for release notes and changes to existing workflows.

<!-- Project status -->
[![Pull Request CI](https://github.com/Miccighel/Crowd_Frame/actions/workflows/ci-pr.yml/badge.svg?event=pull_request)](https://github.com/Miccighel/Crowd_Frame/actions/workflows/ci-pr.yml)
[![Release](https://img.shields.io/github/v/release/Miccighel/Crowd_Frame)](https://github.com/Miccighel/Crowd_Frame/releases)
[![License](https://img.shields.io/github/license/Miccighel/Crowd_Frame)](LICENSE)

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
![AWS](https://img.shields.io/badge/Deploy-AWS-232F3E)

<!-- Social -->
[![Stars](https://img.shields.io/github/stars/Miccighel/Crowd_Frame?style=social)](https://github.com/Miccighel/Crowd_Frame/stargazers)

![GitHub Contributors Image](https://contrib.rocks/image?repo=Miccighel/Crowd_Frame)

:star: Star us on GitHub.

[![Built with Science](https://forthebadge.com/badges/built-with-science.svg)](#original-article)

## Table of Contents

<ul>
    <li><a href="#prerequisites">Prerequisites</a></li>
    <li><a href="#quickstart">Quickstart</a></li>
    <li><a href="#aws-profile">AWS Profile</a></li>
    <li><a href="#environment-variables">Environment Variables</a></li>
    <li><a href="#task-configuration">Task Configuration</a>
    <li><a href="#examples">Examples</a></li>
    <li><a href="#hits-allocation">HITs Allocation</a></li>
    <li><a href="#quality-checks">Quality Checks</a></li>
    <li><a href="#worker-recruitment">Worker Recruitment</a></li>
    <li><a href="#admin-dashboard">Admin Dashboard</a></li>
    <li><a href="#task-results">Task Results</a></li>
    <li><a href="#faq--troubleshooting">FAQ & Troubleshooting</a></li>
    <li><a href="#local-development">Local Development</a></li>
    <li><a href="#dependency-maintenance">Dependency Maintenance</a></li>
    <li><a href="#contributing">Contributing</a></li>
    <li><a href="#original-article">Original Article</a></li>
</ul>

## Prerequisites

- **Git** to clone the repository.
- **AWS CLI v2** to set up the AWS profile.
- **Node.js 24.24.0 or later in the 24 LTS series**. Use the version in [`.nvmrc`](.nvmrc) to match CI.
- **Yarn 4.19.0** via Corepack. The project uses Plug’n’Play.
- **Conda** to create the Python 3.13 environment. You can install Conda with Miniconda or Anaconda.
- **Docker with Compose** if you set `enable_solver=true`.

## Quickstart

1. Get the project source. If you download a GitHub release, extract the source archive and open its folder. To clone the repository, use these commands.

   ```bash
   git clone https://github.com/Miccighel/Crowd_Frame.git
   cd Crowd_Frame
   ```

2. Use the Node version in `.nvmrc`. If you use `nvm`, run these commands from the repository root.

   ```bash
   nvm install
   nvm use
   ```

   ```bash
   corepack enable
   corepack prepare yarn@4.19.0 --activate
   yarn install --immutable
   ```

3. Create and activate the Conda environment.

   ```bash
   conda env create -f environment.yml
   conda activate Crowd_Frame
   ```

4. To check which versions are active in your shell, run these commands.

   ```bash
   aws --version
   node --version
   yarn --version
   python --version
   ```

5. Set up the AWS profile for the account where you want to deploy the batch. [AWS Profile](#aws-profile)
6. Create `data/.env` using the [example configuration](#example-configuration) and set `profile_name` to the AWS profile you just configured.

7. Choose what to deploy. To try the optional [pointwise example](examples/misinformation_assessment_pointwise/), choose a test batch name, set `platform=none` and copy the eight JSON files into an empty `data/build/task/` folder. Move any existing configuration and custom `data/build/skeleton/goldChecker.ts` aside first. [All examples](#examples)

   To deploy your own task files, follow [Manual Configuration](#manual-configuration).

   If you plan to use MTurk or Prolific, set `platform` before running `init.py`. [Worker Recruitment](#worker-recruitment)

8. Run `init.py` from the `data` folder.

   ```bash
   cd data
   python init.py
   ```

9. `init.py` sets up the AWS resources, synchronizes the task files and creates examples for missing files. After deployment, open the HTTPS task URL shown under **Deploy Bucket Endpoint**.

   ```text
   https://<deploy_bucket>.s3.<region>.amazonaws.com/<task_name>/<batch_name>/index.html
   ```

   `init.py` clears the batch cache on CloudFront when the public files change or a previous invalidation did not finish. It shows the task URL under **CloudFront Endpoint**. Add `admin` to that URL to open the [admin dashboard](#admin-dashboard).

   ```text
   https://<cloudfront_domain>/<task_name>/<batch_name>/
   https://<cloudfront_domain>/<task_name>/<batch_name>/admin
   ```

   If you chose the pointwise example, answer the question about reading habits. For each statement, enter a search term, select a simulated result, choose a rating and write at least five words. Select **Finish** after the second statement. The test saves your answers in AWS. [Task Results](#task-results)

## AWS Profile

1. Create an AWS account if needed. Create an IAM user for setup. [AWS Account](https://aws.amazon.com/) · [Create an IAM User](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_users_create.html)

2. Give the user permission to provision the task resources and pass the required roles with `iam:PassRole`. For a first run in a test account, you can attach the AWS managed `AdministratorAccess` policy. It grants full access to AWS services and resources in the account. [AWS Policy](https://docs.aws.amazon.com/aws-managed-policy/latest/reference/AdministratorAccess.html) · [Attach a Policy to an IAM User](https://docs.aws.amazon.com/IAM/latest/UserGuide/access_policies_manage-attach-detach.html)

3. Create an access key for the setup user and run `aws configure`. Enter the access key ID, the secret access key, the region you will use for `aws_region` and `json` as the output format.

   ```bash
   aws configure --profile your_iam_user
   aws sts get-caller-identity --profile your_iam_user
   ```

   Check that `Account` in the result is the AWS account where you want to create the batch.

4. Check the saved profile in `~/.aws/credentials` on macOS and Linux or `%USERPROFILE%\.aws\credentials` on Windows. `init.py` uses this standard file to save the `config-user` and `mturk-user` profiles. [AWS CLI Credentials](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-files.html)

   ```ini
   [your_iam_user]
   aws_access_key_id = your_access_key_id
   aws_secret_access_key = your_secret_access_key
   ```

## Environment Variables

### Example Configuration

Create `data/.env` with these settings for your first deployment. Replace the sample values with your own. Recruitment is manual by default. `server_config=none` skips AWS logger setup.

Use different names for `aws_private_bucket` and `aws_deploy_bucket`. Choose available names when creating new buckets. For the deployment bucket, use lowercase letters, digits and hyphens so its S3 HTTPS address works. [S3 Bucket Naming Rules](https://docs.aws.amazon.com/AmazonS3/latest/userguide/bucketnamingrules.html)

```ini
task_name=ExampleTask
batch_name=Pilot
admin_user=admin
admin_password=replace_with_your_password
server_config=none
profile_name=your_iam_user
aws_region=us-east-2
aws_private_bucket=crowdframeprivatesample
aws_deploy_bucket=crowdframepublicsample
budget_limit=10.00
mail_contact=researcher@example.org
```

Omit `profile_name` if you use the `default` AWS profile.

The **Required When** column shows which variables you need when running `init.py` for setup or `python -m data.download` to download results.

### Task and Deployment

| Variable | Description | Required When | Values and Defaults |
|:---------|:------------|:--------------|:--------------------|
| `task_name` | Task identifier. | Setup and download | See the naming rules below |
| `batch_name` | Batch identifier. | Setup | See the naming rules below |
| `prefer_local_config` | Configuration files to keep from `data/build/task/` during setup. | Optional | `all` for every configuration file, or JSON filenames separated by commas. An empty value selects files by modification time. |
| `task_title` | Custom title displayed in the task. | Optional | Title text |
| `language_code` | Interface language for this batch. | Optional | `en-US` (English, default) or `it` (Italian) |
| `platform` | Recruitment platform. | Optional | `none` (manual recruitment, default), `mturk` or `prolific` |
| `admin_user` | Cognito username for signing in to the admin dashboard. | Setup | 1 to 128 characters without spaces |
| `admin_password` | Initial password for signing in to the admin dashboard. | Setup | 12 to 256 characters without spaces |
| `server_config` | Logging backend selected during setup. | Setup | `aws` to configure AWS logging, `custom` to enter your own endpoint or `none` to skip AWS logger setup |
| `enable_solver` | Enable automatic HIT allocation using the local solver. Requires Docker with Compose. | Optional | `true` or `false` (default) |

Use letters `A` to `Z` or `a` to `z`, digits, underscores, hyphens or periods in `task_name` and `batch_name`. These identifiers form part of the DynamoDB table names, which can be up to 255 characters long. [DynamoDB Naming Rules](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/HowItWorks.NamingRulesDataTypes.html)

Write the task instructions, questionnaires and document text in the language your participants should read. The app displays this content as supplied in the task files. [Configuration Files](#configuration-files)

Use **Enable event logging** in the Generator's **Task Settings** or the `logger` field in `task.json` to control whether the app sends logs. **Logging server URL** sets `server_endpoint`. If set, it takes precedence over the endpoint from setup.

### AWS and Budget

| Variable | Description | Required When | Values and Defaults |
|:---------|:------------|:--------------|:--------------------|
| `profile_name` | AWS CLI profile for setup and DynamoDB exports. | Optional | `default` or another configured profile |
| `aws_region` | AWS region for setup and export. | Setup and download | AWS region, such as `us-east-2` |
| `aws_private_bucket` | Private S3 bucket for task files and configuration. | Setup and download | S3 bucket name |
| `aws_deploy_bucket` | Public S3 bucket for the deployed app. | Setup | Separate S3 bucket name |
| `aws_dataset_bucket` | S3 bucket for additional datasets. Its CloudFront configuration points to an origin in `us-east-2`. | Optional | S3 bucket name. Omit the variable if unused. |
| `budget_limit` | Monthly cost target in USD for the shared `crowdsourcing-tasks` budget. The amount is applied when the budget is created. | Setup | Positive amount, such as `5.00` |
| `mail_contact` | Contact email for AWS budget notifications. | Creating an AWS budget action | Valid email address |

Review the shared monthly budget and configure notifications in AWS Budgets. Use **Pause enrollment** to stop new assignments for a particular batch that uses shared worker access. [AWS Budget Actions](https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-controls.html) · [Admin Dashboard](#admin-dashboard)

### Prolific Settings

| Variable | Description | Required When | Values and Defaults |
|:---------|:------------|:--------------|:--------------------|
| `prolific_api_token` | Token used to access the Prolific Researcher API. | Setup with `platform=prolific` or fetching new Prolific reports | Prolific Researcher API token |
| `prolific_project_id` | Project for the draft study. | Prolific setup if the API provides no current project | Prolific project ID. Defaults to the researcher's `current_project_id` when available. |
| `prolific_completion_code` | Prolific completion code. Leave it empty to generate a code for a new draft with personal links or use the only completed code in an existing study. | Optional for personal links. Required for completion without personal links. | Completion code from the Prolific study |

### Download Settings

| Variable | Description | Required When | Values and Defaults |
|:---------|:------------|:--------------|:--------------------|
| `batch_prefix` | Text to match anywhere in batch names during download. | Optional | Text, such as `Pilot`. Leave empty to include all available batches for the task. |
| `enable_crawling` | Save pages found by the search engine during download. | Optional | `true` or `false` (default) |
| `ip_info_token` | IP address lookup with `ipinfo.io`. | Using IPinfo | API token |
| `ip_geolocation_api_key` | IP address and browser identification with `ipgeolocation.io`. | Using IPGeolocation | API key |
| `ipapi_api_key` | IP address lookup with `ipapi.com`. | Using ipapi | API key |
| `user_stack_token` | Browser identification with `userstack.com`. | Using Userstack | API key |

The downloader sends `ipapi_api_key` and `user_stack_token` over HTTP when it uses those services.

### Search Provider API Keys

To enable search in the task, choose a provider in Step 5 of the Generator. Check the provider instructions below before adding a key to `data/.env`. The build includes all configured search keys in the JavaScript sent to the browser, even for providers you do not select.

| Variable | Description | Required When | Values and Defaults |
|:---------|:------------|:--------------|:--------------------|
| `brave_api_key` | Key for Brave Web Search. See the deployment note below. | Using Brave Search | API key |
| `google_api_key` | Key for an existing Google Custom Search JSON API project. | Using Google Custom Search | API key |
| `google_cx` | Google Programmable Search Engine ID. Set it along with `google_api_key`. | Using Google Custom Search | Search engine ID (`cx`) |
| `pubmed_api_key` | Key for PubMed search in the app. | Using PubMed in the task | NCBI API key |

#### Brave Search (`brave_api_key`)

Brave requires keeping the API key private. `init.py` includes any `brave_api_key` it reads from `data/.env` in the public build, even when Brave is disabled in the task. For a public deployment, leave the key unset and use another search provider. [Brave Search API Authentication](https://api-dashboard.search.brave.com/documentation/guides/authentication)

1. Create an account and log into the Brave Search API dashboard.
2. Activate a plan with Web Search access and create an API key. [Brave Search API Quickstart](https://api-dashboard.search.brave.com/documentation/quickstart)
3. For a local test, run `init.py` without the key. Then set `brave_api_key` only in `data/build/environments/environment.ts` and serve the app on localhost. `init.py` regenerates this file each time it runs. [Local Development](#local-development)

#### Google Custom Search (`google_api_key`, `google_cx`)

Google closed the [Custom Search JSON API](https://developers.google.com/custom-search/v1/overview) to new customers and set January 1, 2027 as the migration deadline for existing customers. Choose another provider for a new task. In existing configurations, `google_api_key` is the API key and `google_cx` is the Programmable Search Engine ID.

#### PubMed eUtils (`pubmed_api_key`)

1. Log into **My NCBI** (or create an NCBI account).
2. Generate an **API key** for NCBI E-utilities from your account settings. The key increases the request limit. [NCBI Account Settings](https://www.ncbi.nlm.nih.gov/books/NBK53593/)
3. Set this key as `pubmed_api_key` in `data/.env` if you select PubMed in the Generator. The app includes the key in its PubMed search requests.

## Task Configuration

You can configure a task by editing its JSON files or by using the Generator. Both methods use the same configuration files. [Configuration Files](#configuration-files)

### Manual Configuration

1. Copy the eight JSON files from one of the [examples](#examples) into `data/build/task/`. Create the folder if needed. For [Magnitude Estimation With Training](examples/misinformation_assessment_magnitude_estimation_with_training/), use the files in its `task/` folder and copy its `goldChecker.ts` into `data/build/skeleton/`.
2. Edit the files for your task. Set `task_name` and `batch_name` in `data/.env` for this deployment.
3. Run `python init.py` from the `data` folder. The script uploads the configuration to the private S3 bucket and creates samples for any files missing both locally and in S3. [Quickstart](#quickstart)

To replace the configuration of a deployed batch, put the corrected JSON files in `data/build/task/` and set the exact `task_name` and `batch_name` in `data/.env`. From the Core root, use `all` to replace all eight files or list just the files you want to take from disk.

```bash
prefer_local_config=all python data/init.py
# Or choose specific files
prefer_local_config=hits.json,task.json python data/init.py
```

You can also set `prefer_local_config` in `data/.env`. Remove it after the deployment to return to the default behavior. All selected files must exist locally and contain valid JSON. The remaining files are selected by modification time using the same batch.

To create `hits.json` with the solver, follow the [terminal instructions](#solver-from-the-terminal).

When you switch batches, check the files in `data/build/task/`. `init.py` can reuse files left there by a previous run. Move them out of the folder or replace them if they belong to another batch. Check `data/build/skeleton/goldChecker.ts` as well. A custom [gold check](#gold-checks) stays in place when you change the task or batch name.

For an existing batch, use its exact name and start from its current S3 files. Before publishing, `init.py` downloads a file from S3 if the remote copy is newer or the local copy is missing. If there is no exact batch match, the script can use a single partial match. It stops if the name matches several batches and none matches exactly.

### Generator

1. Open `admin` in the batch folder. If the task URL ends in `index.html`, replace that part with `admin`. [Admin Dashboard](#admin-dashboard)

   ```text
   https://<deploy_bucket>.s3.<region>.amazonaws.com/<task_name>/<batch_name>/admin
   ```

2. Sign in with the batch's Cognito administrator account. For a new account, use the `admin_user` and `admin_password` from `data/.env`. The local app uses the same account.
3. Select **Generator** in the sidebar. To start from an existing configuration, open **Copy settings from a deployed batch** and choose a batch from the private bucket. Your changes will be uploaded to the batch you opened.

#### Step Overview

1. Use **Questionnaires** to add questions before or after the task.
2. Use **Dimensions** to define what workers evaluate in each HIT.
3. Use **General Instructions** to explain the task before it starts.
4. Use **Evaluation Instructions** to guide workers during the task.
5. Choose a provider in **Search Engine** and add domain filters if needed. [Search Provider API Keys](#search-provider-api-keys)
6. Set **Assessment mode**, **Maximum attempts**, **Task time limit (hours)** (`time_assessment`) and annotation options in **Task Settings**. Use **Choose a HIT file** to choose a HITs JSON file. A document has a countdown when the base duration plus its extra time is greater than zero. With **Disable Forms**, the countdown locks assessment inputs at zero. Participants can continue if their answers are valid. See [HITs Allocation](#hits-allocation) and [Video Playback](#video-playback).
7. Set access rules in **Worker Checks**. You can allow or block worker IDs and use participation in previous batches in those checks.
8. Review the configuration in **Summary** and select **Upload configuration**. Check **Upload Result**, then open the worker page to verify the updated configuration.

For tasks that use the stepper, select **Add Message** in **Task Settings** to add a note to the outcome screen. You can also set `messages` in `task.json` to an array of strings. The notes appear in order under **Additional messages**, before the optional comment. Use wording that also makes sense if the participant has to try again.

#### Document Fields

By default, the browser receives all document fields. **Show to participants** controls which fields appear on screen. Workers can still inspect the other fields the browser receives.

For stepper batches with personal links, you can limit the fields the browser receives.

1. In **Task Settings**, turn on **Limit document fields sent to participants**, or set `worker_document_fields` in `task.json`.
2. Include `id` and every field needed for display, timing or [gold checks](#which-fields-can-a-gold-check-read). Use the field names from your [HITs file](#hits-file). For example, `"worker_document_fields": ["id", "text"]` sends only the ID and text of each document.
3. Run `init.py` to rebuild the document model. Test the deployed worker page with a test batch. When you load the full JSON files locally, the browser can read all their fields.

Selecting an object or list shares all its contents. Keep private values in separate fields in `hits.json` and leave them out of `worker_document_fields`. The worker API applies the same filter when assigning a HIT and when restoring saved documents. The export keeps the complete documents in `workers_documents.csv`.

#### Video Playback

To require workers to finish a video before moving on in a pointwise task, turn on **Require full video playback** in **Task Settings**. This option is off by default. In `task.json`, set `"require_video_completion": true` and mark each video attribute with `"is_video": true`.

The browser checks which sections workers have played and lets them continue after they finish each visible video file. It saves playback completion for the current attempt so workers can resume from their personal link. The requirement applies to native video files in pointwise tasks. YouTube embeds, annotator mode and timed steps that hide the content at expiry fall outside its scope.

### Examples

Each folder in [examples/](examples/) contains a small task. A worker receives one HIT. The table shows how many assignments are available and what to try in each one. The pointwise and conversational examples use JSONPlaceholder for simulated results and require internet access.

| Example | HITs | What to Try |
|:--------|-----:|:------------|
| [Pointwise assessment](examples/misinformation_assessment_pointwise/) | 2 | Answer one question, then rate two statements. Select a simulated search result and explain each rating in at least five words. |
| [Pairwise assessment](examples/misinformation_assessment_pairwise/) | 2 | Choose A or B in each of two pairs. Rate both statements for truthfulness and agreement. |
| [Conversational assessment](examples/misinformation_assessment_conversational/) | 2 | Follow the chat prompts to select a simulated source and assess two statements. |
| [Saved search results](examples/misinformation_assessment_preretrieved_results/) | 1 | Select a source for each of three statements. Compare the results with the entries under each document ID in `search_engine.json`. |
| [Magnitude estimation with training](examples/misinformation_assessment_magnitude_estimation_with_training/) | 1 | Estimate three bar lengths, then rate two statements. Follow the instructions in the example folder. |
| [Explanation comparison](examples/misinformation_assessment_explanations_comparison/) | 2 | Judge two climate claims, rank three explanations for each and explain your choices. |
| [Model comparison](examples/misinformation_explanation_comparison/) | 2 | Rank three model outputs for each of two claims. Compare the model fields in `hits.json` with the labels in `task.json`. |
| [Review quality](examples/reviews_quality_analysis_multidimensional/) | 2 | Rate two product reviews on several scales and explain each assessment in at least ten words. |
| [Adverse drug events](examples/adverse_drug_events_annotation/) | 2 | Highlight a symptom in each of two fictional reports and select **Effect**. Delete an annotation and select the text again. |
| [Italian laws](examples/italian_laws_reference_annotation/) | 1 | Highlight the reference to decree 495 of 1992. Select **Riferimento**, enter the number and year, and save the annotation. |
| [Longitudinal studies](examples/longitudinal_studies_survey/) | 2 | Complete three questionnaires without documents. Enter two previous studies to see the questions repeat. Use fictional answers. |

Use the [Quickstart](#quickstart) for your first test. To switch examples, choose a different batch name and replace all eight JSON files. Move any custom checker out of `data/build/skeleton/` before trying another example. The example tokens are public. Generate fresh input and output tokens for every HIT before recruiting workers. [HITs Allocation](#hits-allocation)

### Configuration Files

The published configuration lives under `<task_name>/<batch_name>/Task/` in the private S3 bucket.

| File | Description |
|:-----|:------------|
| `questionnaires.json` | Questions shown before or after the task. |
| `dimensions.json` | Evaluation dimensions for each HIT. |
| `instructions_general.json` | Instructions shown before the task. |
| `instructions_evaluation.json` | Instructions shown during the evaluation. |
| `search_engine.json` | Search provider and filter settings. |
| `task.json` | Task settings such as the modality, time limit and allowed attempts. |
| `hits.json` | The units assigned to workers. |
| `workers.json` | Worker access rules. |

### Administrator Authentication

The dashboard uses a Cognito user pool and Generator API shared by batches in the same AWS region and private bucket. `init.py` grants the administrator in `admin_user` access to the batch. When adding another batch for an existing account, enter that account's password in `admin_password`. Reset administrator passwords from the Cognito console.

### Worker Access

Workers open the task URL as Cognito guests. Stepper batches support personal links and share a guest identity pool, IAM role and private resume table within the same AWS region and private bucket. The worker API checks the batch and session, loads the assigned HIT and its configuration, and saves answers and position in the DynamoDB ACL and Data tables.

Workers can select **Copy personal link** and open the link in another browser or on another device. Their assignment, attempt number, answers, recorded times and original deadline carry over. Keep the link private. Opening it in another tab transfers saving to that tab.

If the server accepts a successful **Finish** before the deadline, the same tab can retrieve the completion code for up to one minute after the deadline. Keep the tab open until the code or completion link appears. The deadline still applies to saving answers, retrying and reopening the task.

Use HTTPS for the deployed worker app. To test on localhost, use the AWS environment generated for your test batch. Use a separate batch for tests that need to start from scratch and allow enough time with `time_assessment`. Deleting an ACL record revokes its personal link and removes that access entry. [Local Development](#local-development)

Conversational tasks use a separate worker flow. Set `modality` to `conversational` in `task.json` before deployment. Clearing the ACL for a conversational task resets access. Downloads across batches use the researcher profiles. [Task Results](#task-results)

## HITs Allocation

A HIT is a unit of work assigned to a worker. Save the batch's HITs in `hits.json`.

### HITs File

Use a JSON array with one object per HIT.

| Field | Description |
|:------|:------------|
| `unit_id` | Unique string that identifies the HIT within the batch. |
| `token_input` | Unique input token for the HIT. Use a string. |
| `token_output` | Unique output token for the HIT. Use a string. |
| `documents_number` | Number of elements in `documents`. |
| `documents` | Array of elements assigned to the worker. Give each element a string `id`. Add attributes such as `text` as needed. |

Give each distinct document a unique `id`. Reuse that ID across HITs even when the document appears in a different position. If a document needs its own settings, add a `documents_params` object to the HIT and use the document ID as the key. For a survey with only questionnaires, use an empty `documents` array and set `documents_number` to `0`.

This example contains one HIT with one document.

```json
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
```

To deploy a prepared file, put it in `data/build/task/` before running `init.py`. In the Generator, use **Choose a HIT file** in **Task Settings**, then review the HITs and select **Upload configuration** in **Summary**. [Task Configuration](#task-configuration)

### Manual Allocation

This method uses one attribute to define classes and gives every document the same exact number of appearances. Use the solver for several attributes or a minimum number of appearances. [Automatic Allocation](#automatic-allocation)

1. Group the documents by the value of the chosen attribute. Each document belongs to one class and has a unique ID in the source list.
2. Choose the number of documents per HIT, the quota for each class and the exact number of appearances per document. Use positive whole numbers. The class quotas must add up to the HIT size.
3. Calculate the total number of HITs. With $n$ documents, $k$ documents per HIT and $p$ appearances per document, the total is $m = \frac{n \cdot p}{k}$. Check that $m$ is a whole number. For each class, its quota times $m$ must equal its number of documents times $p$. The quota must be at most the number of distinct documents in that class.
4. Fill the HITs one class at a time.

   ```text
   Start with m empty HITs.
   For each class:
       Repeat its list of documents p times in the same order.
       Split the list into blocks of the same size as the class quota.
       Add block i to HIT i for each i from 1 to m.
   ```

   Every block has distinct documents because it is at most as long as the original class list. For example, with documents `A`, `B`, `C`, a quota of two and two appearances per document, the repeated list `A B C A B C` gives the blocks `A B`, `C A` and `B C`.
5. If the task allows it, shuffle the documents within each HIT. Give each HIT its own unit ID and tokens, set the document count and save the array as `hits.json`. You can also save the allocation matrix for reference.

### Automatic Allocation

#### In the Generator

1. Start Docker with Compose, set `enable_solver=true` in `data/.env` and run `python init.py` from the `data` folder. This starts the solver version specified in `data/docker/docker-compose.yml`. [Environment Variables](#environment-variables)
2. Run `yarn serve` from the project root, open `/admin` and select **Generator**. Angular forwards requests to the solver. In **Task Settings**, select **Choose a document file** and load a nonempty JSON array of documents. Give each document a unique, nonempty string in its `id` field. If all documents omit `id`, the Generator uses the first attribute with a unique, nonempty string for every document. Use string values for the attributes you want to use as categories. [Local Development](#local-development)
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

An attempt passes when the forms are valid, the time requirement is met and every gold check passes. The browser runs the gold checks. For Prolific batches with personal links, WorkerResume checks the saved completion records and the results reported by the browser before returning the completion code. It does not run your TypeScript rules again.

### Gold Checks

A gold check compares a worker's answers or notes with an expected result you define. **Marking a document and a dimension only selects the inputs.** The generated checker accepts every answer until you write a rule. It also returns `[true]` when there are no gold documents to check.

1. In [`hits.json`](#hits-file), include the uppercase text `GOLD` anywhere in the document ID. For example, use `GOLD-D2`. Keep the same ID wherever that document appears.
2. In **Dimensions**, turn on **Gold Dimension** for each answer you need, or set `"gold": true` on the dimension in `dimensions.json`.
3. Edit `data/build/skeleton/goldChecker.ts`. If the file is missing, run `init.py` for a test batch to generate it. Inside `performGoldCheck`, write your rule between the two `CONTROL IMPLEMENTATION` comments. Set `goldCheck` to `false` when the current document fails.
4. Run `init.py` again to build and publish the checker for the test batch. Uploading JSON files through the Generator leaves the compiled rule unchanged. Test a passing and a failing answer before recruiting workers.

Each entry in `goldConfiguration` contains the `document`, the selected `answers` and any available `notes`. Replace `<name>` with the dimension name from `dimensions.json`.

- For a pointwise rating in the stepper, read `answers["<name>_value"]` and, if requested, `answers["<name>_justification"]`. For ratings of two elements in a pair, the keys end in `_value_element_0` and `_value_element_1`.
- In the chat, `answers["<name>"]` holds an array of answers across documents.

#### Which Fields Can a Gold Check Read?

The checker runs in the browser. If you set [`worker_document_fields`](#document-fields), include every document field your rule reads. For example, a rule that uses `document.text` needs `text` in the list. If the rule uses only `document.id` and the worker's rating, include `id`. The rating comes from the form, so you can leave it out of the list.

Omitted document fields stay unavailable after a reload. If a missing field should fail the check, handle that case explicitly in your rule.

Workers can inspect the rule and any values it uses. For stepper batches with personal links, you can keep a reference answer private by storing it in `hits.json` and excluding it from `worker_document_fields`. Compare it with the responses after collection. [Join the document and answer CSV files](#analysis-csv-files) for this comparison. It does not change the outcome of an attempt.

#### Test a Gold Check

1. In a copy of the [pointwise example](examples/misinformation_assessment_pointwise/), keep only the first HIT in `hits.json`. Set its first document ID to `GOLD-one` and enable `gold` for `truthfulness` in `dimensions.json`.
2. Add the following rule to the checker. For this test, the expected rating is **Mostly False**. Its `value` in `dimensions.json` is `"3"`.

   ```typescript
   goldCheck = document.id === "GOLD-one" && String(answers["truthfulness_value"]) === "3";
   ```

3. Deploy the test batch. Complete all required fields and meet the time requirement on both attempts. Choose **False** (`"2"`) for the first document and finish the attempt. Retry with **Mostly False** (`"3"`).
4. Run [`download.py`](#task-results). In `workers_answers.csv`, check the rows for each attempt. Both `gold_checks` and `global_outcome` should change from `False` to `True`, while `time_spent_check` stays `True`.

For a rule that compares several documents and checks a practice round, see the [training example checker](examples/misinformation_assessment_magnitude_estimation_with_training/goldChecker.ts).

## Worker Recruitment

Choose how to recruit workers before you run `init.py`. Set `platform` in `data/.env` to `none` for manual recruitment, `mturk` for Amazon Mechanical Turk or `prolific` for Prolific. Prepare the batch configuration and its HITs before recruiting. [Task Configuration](#task-configuration) · [HITs Allocation](#hits-allocation)

### Manual Recruitment

1. Set `platform=none` in `data/.env` and run `python init.py` from the `data` folder.
2. Share the HTTPS link printed under **Deploy Bucket Endpoint** with your participants. Use a separate batch to test the worker page, since starting the task can reserve a HIT.
3. If you want to assign IDs yourself, give each worker a distinct link with their ID in `workerId`. Crowd_Frame generates an ID for a new worker who opens the task without one.

   ```text
   https://<deploy_bucket>.s3.<region>.amazonaws.com/<task_name>/<batch_name>/index.html?workerId=worker01
   ```

### Amazon Mechanical Turk

1. Set `platform=mturk` and run `python init.py` from the `data` folder. This generates `data/build/mturk/index.html` and `data/build/mturk/tokens.csv` for the batch.
2. In MTurk Requester, create or edit a project. Set the reward, time limit and worker qualifications. Open the HTML source editor under **Design Layout** and paste the contents of `data/build/mturk/index.html`.
3. Check that the task link in the HTML starts with `https://`. If the link to CloudFront starts with the domain name, add `https://` to the `href` before saving the project.
4. Choose **Publish Batch** for the project and upload `data/build/mturk/tokens.csv` when prompted for the batch data. The file supplies the `tokens` variable used by the wrapper to check the output token in the browser.
5. Preview the batch and check that the task link opens the correct batch. Review the cost, publish the batch and track submissions in **Manage**. [MTurk Requester Guide](https://docs.aws.amazon.com/AWSMechTurk/latest/RequesterUI/PublishingYourBatchofHITs.html)

### Prolific

1. Set `platform=prolific` and `prolific_api_token` in `data/.env`. Set `prolific_project_id` if you want to choose the project or if the API provides no current project. For a new draft with personal links, leave `prolific_completion_code` empty to generate a fresh code. Use a fresh code when replacing a draft whose previous frontend contained the old code. [Prolific Settings](#prolific-settings)
2. Run `python init.py` from the `data` folder. It looks for the exact internal study name `<task_name>_<batch_name>`. If it finds the study, it leaves its settings as they are. Otherwise it creates a draft with the task URL, general instructions and one recruitment place per HIT. Check the study ID printed by the script.
3. For a batch with personal links, `init.py` stores the completion code in the private batch registry. If you omit the code, it generates one for a new draft or uses the only completed code in an existing study. If the study has several completed codes, set `prolific_completion_code` to the one you want to use. The worker can use **Continue to Prolific** after completion, including after reloading the outcome. For a batch without personal links, set `prolific_completion_code` in `data/.env` and rerun `init.py` before recruiting.
4. Open the study in Prolific. Check the audience, places, estimated duration, reward and completion action. A draft created by `init.py` sets the completion code to approve submissions automatically. Preview the study to verify the participant ID and the **Continue to Prolific** link. Publish the study from Prolific when ready. [Previewing Your Study](https://researcher-help.prolific.com/en/articles/445131-previewing-your-study)

If you create the draft yourself in Prolific, use the internal name `<task_name>_<batch_name>` so the downloader can match the study to the batch. Use **External Study Link** with URL parameters and check that the preview link passes the participant ID as `workerID`. The API draft uses these parameters.

```text
https://<deploy_bucket>.s3.<region>.amazonaws.com/<task_name>/<batch_name>/index.html?workerID={{%PROLIFIC_PID%}}&studyID={{%STUDY_ID%}}&sessionID={{%SESSION_ID%}}&platform=prolific
```

For a manually configured completion redirect, use the code from the study. If you set `prolific_completion_code`, use the same code in both places.

```text
https://app.prolific.com/submissions/complete?cc=<COMPLETION_CODE>
```

[Prolific Data Collection](https://researcher-help.prolific.com/en/articles/445127-data-collection)

## Admin Dashboard

Open the `admin` page in the batch folder. If your task URL ends in `index.html`, replace that part with `admin`. Sign in with the batch's Cognito administrator account. [Administrator Authentication](#administrator-authentication)

- **Generator** opens when you sign in with shared administrator access. You can edit and upload a configuration for the current batch or copy one from a batch you can read. Copying a configuration from a batch you can only read generates fresh HIT tokens. Access to worker records requires a separate permission. Drafts close with the Generator session. [Generator](#generator)
- **ACL** shows worker access and HIT assignments. Select **Details** to inspect a record or **Copy JSON** to copy it. [Worker Access](#worker-access)
- **Data** shows worker records. Enter a **Worker ID** and choose **Load first page** or **Load all for this worker**.
- **Private bucket** lists the S3 objects for the task and batch. Use the filter to narrow the list by object key.
- **ACL and HIT token check** compares assignments for your current public IP with `hits.json`. Use **Scan now** to find missing HITs or token mismatches.

With shared administrator access, **Delete record** works for ACL entries with a HIT and for Data records when your account has permission to delete records in this batch. Setup grants this permission to the batch administrator. Deleting an ACL record revokes its personal link. Delete any associated Data records separately. Private bucket and Health remain read-only. For batches with shared worker access, **Pause enrollment** stops new assignments and **Resume enrollment** reopens them. Workers with an existing assignment can continue or reopen it through their personal link. Manage recruitment separately on your crowdsourcing platform.

## Task Results

1. In `data/.env`, set `task_name` and the AWS settings for the task. The downloader uses `config-user` for the private S3 bucket, `profile_name` for DynamoDB and `mturk-user` for MTurk. Make sure the profiles from setup are available. [AWS Profile](#aws-profile)
2. Leave `batch_prefix` empty to include all available batches. It matches text anywhere in the batch name, so `Pilot` also matches `Study-Pilot-1`. Each selected batch must still have its ACL table. [Download Settings](#download-settings)
3. Run these commands from the repository root.

   ```bash
   conda activate Crowd_Frame
   python -m data.download
   ```

Open `data/result/<task_name>/` for the results.

| Folder | Contents |
|:-------|:---------|
| `Task` | Saved configuration for each batch. |
| `Data` | One JSON file per worker with snapshots of their work. |
| `Resources` | Details about worker IP addresses and browsers, when available. |
| `Dataframe` | CSV files for analysis and platform reports. |
| `Crawling` | Saved search result pages and fetch metadata when crawling is enabled. |

A successful download rebuilds the task CSVs for the selected batches. The worker JSON files keep previously saved snapshots from other batches. Keep a copy of the CSVs if you need to compare two separate downloads.

### Saved Configuration

Open `Task/<batch_name>/` to find configuration files such as `hits.json`, `dimensions.json` and `task.json`. The downloader fills missing files from the private S3 bucket. When S3 has no configuration files for the batch, it looks in `data/tasks/<task_name>/<batch_name>/task/`. Existing copies in `Task` are kept. [Configuration Files](#configuration-files)

### Worker Snapshots

Each file in `Data` is a JSON array. The same worker can have snapshots for several batches or assignments. A snapshot contains the saved checks, questionnaire and document answers, comments, logs and related task data. Use `worker.identifier`, `task.batch_name` and `task.unit_id` to find the records you need.

The filename uses the worker ID when the name is valid and available. Otherwise the downloader uses a readable name with a stable suffix. The original ID stays in `worker.identifier`. `source_path` is relative to the `data` folder, and the other `source_*` fields identify the DynamoDB tables. Here are the identifying fields from one snapshot.

```json
[
    {
        "source_path": "result/Science-Demo/Data/worker01.json",
        "source_data": "Crowd_Frame-Science-Demo_Pilot-1_Data",
        "source_acl": "Crowd_Frame-Science-Demo_Pilot-1_ACL",
        "source_log": null,
        "task": {
            "task_name": "Science-Demo",
            "batch_name": "Pilot-1",
            "unit_id": "unit_0"
        },
        "worker": {
            "identifier": "worker01"
        }
    }
]
```

### IP and Browser Details

The files in `Resources` use the same base name as the worker snapshot. For `worker01.json`, look for `worker01_ip.json` and `worker01_uag.json`. The first file is keyed by IP address and the second by the user agent string. The fields available depend on the data collected and the lookup providers you configure. Keep these files private because they contain IP addresses and browser details. [Download Settings](#download-settings)

### Crawled Pages

Set `enable_crawling=true` to fetch the URLs saved in `workers_urls.csv`. The downloader fetches each distinct URL and reuses successful captures from previous runs when available. Use `response_uuid` to join the search result rows to `workers_crawling.csv`. Several search rows can refer to the same capture.

- `Crawling/Metadata/<UUID>_metadata.json` records the URL, fetch time and status or error. Its `attributes` contain the fetch details. Its `data` contains response headers or the error description.
- `Crawling/Source/<UUID>_source.<ext>` holds the response body when it was saved. The extension depends on the response type, for example `.html` or `.pdf`.

### Analysis CSV Files

Start with `workers_acl.csv` for worker access and assignments and `workers_answers.csv` or `workers_questionnaire.csv` for the responses. Files and columns depend on what the task recorded.

| File | Contents |
|:-----|:---------|
| `workers_acl.csv` | Worker access, assignment and attempt details. |
| `workers_answers.csv` | Saved document answers, with columns for the evaluation dimensions. |
| `workers_documents.csv` | One row per document position in each HIT, including unassigned HITs. Attributes come from `hits.json`. |
| `workers_questionnaire.csv` | Questionnaire answers. |
| `workers_dimensions_selection.csv` | Dimension selections and their timestamps. |
| `workers_notes.csv` | Worker annotations. |
| `workers_comments.csv` | Comments left by workers. |
| `workers_urls.csv` | Search queries and retrieved results for each assignment. |
| `workers_crawling.csv` | Fetch results and local paths for crawled pages. |
| `workers_logs.csv` | Logger events ordered by worker and client time. |
| `workers_ip_addresses.csv` | IP address information by worker and batch. |
| `workers_user_agents.csv` | Browser and device information by worker and batch. |
| `workers_mturk_data.csv` | MTurk HITs and approved assignments. |
| `workers_prolific_study_data.csv` | Prolific studies and submissions. |
| `workers_prolific_demographic_data.csv` | Prolific participant demographics by submission. |

When logger events are available, `Logs-Partial.zip` also contains the separate CSVs by worker.

Match `workers_documents.csv` to `workers_answers.csv` using `task_name`, `batch_name`, `unit_id` and `document_index`. Positions start at zero. Use `document_id` to group the same content across HITs. If the download warns that an ID refers to different documents or that saved documents differ from `hits.json`, check the worker snapshots before grouping results.

#### Attempts and Outcomes

In `workers_acl.csv`, an empty `unit_id` means the worker had an access record without a HIT. Filter for a nonempty `unit_id` when counting assignments. Count distinct `worker_id` values within each task and batch if you want the number of people. In the shared worker flow, status `401` means all remaining HITs were occupied and `402` means all HITs had already been completed.

To estimate abandonment, start with assigned rows where `paid` is false. Check `time_expiration_parsed` or `time_expired` to separate expired assignments from work still in progress. Use the saved `global_outcome` to identify attempts that failed the quality checks. An expired assignment with no recorded completion or quality check outcome is a candidate for abandonment. The export only includes access records saved by the app.

1. Use `worker_id`, `task_name`, `batch_name` and `unit_id` to match assignments to answers and search results.
2. Use `try_current` to group saved answers by attempt. Where present, `try_last` gives the latest attempt recorded in the snapshot.
3. A worker can save answers to the same document several times in one attempt. Use `action` to see how each row was saved and `time_submit_parsed` to see the order.
4. To verify the outcome of an attempt, match its number to `checks[].serialization.info.try` in the worker snapshot and read `checks[].serialization.checks.globalOutcome`.
5. In `workers_urls.csv`, `index_selected` is the recorded selection order starting at `0`. A value of `-1` means no selection was linked to that row. In `workers_dimensions_selection.csv`, use `selection_timestamp_parsed` to inspect the order of dimension selections.

`paid` is the assignment flag from the ACL. Crowd_Frame sets it when the worker finishes the assignment successfully. All exported rows for the assignment share that flag. In `workers_answers.csv`, `global_outcome` gives the saved outcome of the specific attempt. A missing flag or outcome is exported as an empty cell. Use the platform reports to check submission approval.

This example shows two saves for the same document in one pointwise attempt. The rating column is `score_value` because the dimension is named `score`.

```csv
worker_id,task_name,batch_name,unit_id,try_current,action,document_id,score_value,time_submit_parsed
worker01,Science-Demo,Pilot-1,unit_0,1,Back,D2,2,2026-03-19 10:00:00
worker01,Science-Demo,Pilot-1,unit_0,1,Finish,D2,6,2026-03-19 10:03:00
```

#### Platform Reports

The MTurk report matches each HIT to a selected batch using the task link in the published MTurk page. It includes approved assignments.

Join the two Prolific CSVs on `study_id` and `submission_id`. Both have `task_name` and `batch_name` for filtering and `submission_completion_code` for the code used by the participant. The study report includes the configured codes as a JSON array in `study_completion_codes` and the participant ID collection method in `study_prolific_id_option`. The reports retain their column headers when individual fields are empty.

With `prolific_api_token` configured, the downloader fetches the two reports for the selected Prolific batches. Without the token, it can reuse the saved reports if both match the studies and have the expected columns. A download without Prolific batches keeps any saved Prolific reports. [Prolific Settings](#prolific-settings)

## FAQ & Troubleshooting

### Setup

- **The script cannot find `.env`.** Save it as `data/.env`. If your file manager hides extensions, check that the filename does not end in `.txt`. Run the commands from the folders shown in the [Quickstart](#quickstart). In VS Code, open the repository folder before starting the terminal.
- **The configuration uses Toloka.** Choose `none`, `mturk` or `prolific` in `data/.env`. [Worker Recruitment](#worker-recruitment)

### Angular Build

If Angular reports an unsupported Node.js version or Yarn is using a different version, check both from the repository root.

```bash
node --version
yarn --version
yarn node --version
```

Compare the versions with `.nvmrc` and the `packageManager` field in `package.json`. If you use `nvm`, run `nvm use` from the repository root and follow the Corepack steps in the [Quickstart](#quickstart). If the versions still differ, use `command -v node` and `command -v yarn` on macOS and Linux, or `where.exe node` and `where.exe yarn` on Windows, to see which executables the shell finds. Use Yarn for the project dependencies.

If you suspect a stale build cache, stop the development server and run these commands from the repository root. Then retry the same build or start the development server again.

```bash
yarn ng cache info
yarn ng cache clean
```

The Angular cache for this project is in `.cache/`. [Angular CLI Cache](https://angular.dev/cli/cache)

### Solver and Docker

If the solver fails to start with `enable_solver=true`, start Docker and check that the terminal can reach it and run Compose.

```bash
docker info
docker compose version
```

If both commands work but `init.py` still reports a Docker connection error, check the Python connection with the `Crowd_Frame` environment active.

```bash
python -c "import docker; print(docker.from_env().ping())"
```

The Python check should print `True`. On Windows, if the Python error mentions `npipe://` or `pywin32`, make sure Docker Desktop is running and reinstall the Python requirements in the active environment. The Docker Python package installs `pywin32` on Windows. [Docker Info](https://docs.docker.com/reference/cli/docker/system/info/) · [Docker Compose Version](https://docs.docker.com/reference/cli/docker/compose/version/)

### A Worker Cannot Continue

1. Check that the worker is opening the correct batch. For batches with personal links, ask the worker to reopen their own link to continue from the last saved step. [Worker Access](#worker-access)
2. Open the **ACL** view for the same batch and check the worker's assignment, status and remaining attempts. If the problem started after updating `hits.json`, use **ACL and HIT token check** to compare the ACL entries for your current public IP with the deployed HITs. [Admin Dashboard](#admin-dashboard)
3. If you need a clean run for testing, create a new batch. A new batch gives you separate assignments and leaves the existing study data available.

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

The worker page uses the AWS settings from `data/build/environments/environment.ts` for access, assignments and saves. In batches with personal links, the worker API reads `hits.json`, `task.json` and `workers.json` from the private S3 bucket even when the local app reads its JSON files from disk. To test changes to those files end to end, rerun `init.py` for the test batch. If you make the changes in the Generator, use **Upload configuration** to publish them to S3. [Manual Configuration](#manual-configuration)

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

Run these commands from the repository root.

### Frontend Dependencies

Check direct and transitive dependencies for known vulnerabilities. [Yarn Audit](https://yarnpkg.com/cli/npm/audit)

```bash
yarn npm audit --all --recursive
```

Choose the packages to update in Yarn's interactive list. Review the resulting changes to `package.json` and `yarn.lock`. Use `yarn why package-name` to see which dependency brings in a package. [Yarn Upgrade Interactive](https://yarnpkg.com/cli/upgrade-interactive)

```bash
yarn upgrade-interactive
```

For Angular upgrades that require migrations, use `yarn ng update` and follow the instructions for the target version. After an upgrade, run the [Release Checks](#release-checks) and try the app with the [local development commands](#local-development). [Angular Update Guide](https://angular.dev/update-guide)

### Python Dependencies

Use the Python 3.13 environment from `environment.yml`. Install the maintenance tools if you need them, then audit the versions pinned in `requirements.txt`. [pip-audit](https://github.com/pypa/pip-audit)

```bash
conda activate Crowd_Frame
python -m pip install pip-tools pip-audit
pip-audit --no-deps -r requirements.txt
```

Change `requirements.in` when you add a dependency or change a version constraint. Run the command below without `--upgrade-package package-name` to regenerate the lockfile after an edit. To refresh one pin, replace `package-name` with the package you want to update. The resolver keeps the other pins where the constraints allow it. For a full refresh, use `--upgrade` in place of `--upgrade-package package-name`. [pip-tools](https://pip-tools.readthedocs.io/en/stable/)

```bash
pip-compile --index-url=https://pypi.org/simple --no-emit-index-url \
    --upgrade-package package-name --output-file=requirements.txt requirements.in
```

Review the generated `requirements.txt`, then install and check the new pins.

```bash
python -m pip install -r requirements.txt
python -m pip check
pip-audit --no-deps -r requirements.txt
```

### Release Checks

Use the generated configuration files for a test batch as described in [Local Development](#local-development). Run the frontend checks from the repository root.

If your change affects interface text, update the catalogs before building. [Update Translations](#update-translations)

```bash
yarn install --immutable
yarn tsc --noEmit -p tsconfig.app.json
yarn lint
yarn ng build --configuration production
yarn ng build --configuration production-it
```

Run the Python checks above in the `Crowd_Frame` environment. Review the dependency changes before committing. Keep them in a separate commit when possible.

## Contributing

1. Fork Crowd_Frame on GitHub and clone your fork.
2. Create a branch for your change.

   ```bash
   git checkout -b feature/your-change
   ```

3. Make your changes and run the [Release Checks](#release-checks).
4. Stage the files you changed, replacing `path/to/file` with their paths. Commit the changes and push the branch to your fork.

   ```bash
   git add path/to/file
   git commit -m "Describe your change"
   git push -u origin feature/your-change
   ```

5. Open a pull request against Crowd_Frame. Describe what changed and how you tested it.

The frontend workflow checks TypeScript, runs lint, checks Italian translations against the current source and builds both language versions. It runs on pull requests and can also be started manually. [CI Workflow](.github/workflows/ci-pr.yml)

## Original Article

If you use Crowd_Frame in your research, please cite the paper presented at WSDM 2022. You can copy the citation below or use **Cite this repository** on GitHub to get it in APA or BibTeX. [Citation File](citation.cff)

### BibTeX

```bibtex
@inproceedings{conference-paper-wsdm2022,
  author    = {Soprano, Michael and Roitero, Kevin and Bombassei De Bona, Francesco and Mizzaro, Stefano},
  title     = {{Crowd\_Frame}: A Simple and Complete Framework to Deploy Complex Crowdsourcing Tasks Off-the-Shelf},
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

### Plain Text Citation

Soprano, M., Roitero, K., Bombassei De Bona, F., & Mizzaro, S. (2022). *Crowd_Frame: A Simple and Complete Framework to Deploy Complex Crowdsourcing Tasks Off-the-Shelf*. In **Proceedings of the
Fifteenth ACM International Conference on Web Search and Data Mining (WSDM ’22)** (pp. 1605–1608). Association for Computing Machinery. [DOI 10.1145/3488560.3502182](https://doi.org/10.1145/3488560.3502182)
