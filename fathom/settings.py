"""Everything a run reads from its environment, read once by the drivers and handed on as `Settings`."""

from typing import Optional

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
)
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    EnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

CLAUDE_CODE_VERSION = "2.1.328"  # the Claude Code the action installs (action.yml's claude-code-version default)
MAX_TURNS = 60
ATLAS_FOLDER = "docs/atlas"


GROUP = ConfigDict(
    frozen=True,
)


class RunSettings(BaseModel):
    """Where a run works: the checkout it runs on, and the folder its outputs go to."""

    model_config = GROUP

    workspace: str = Field(
        ".",
        validation_alias=AliasChoices(
            "FATHOM_WORKSPACE",
            "GITHUB_WORKSPACE",
        ),
        description="the checkout the run rates (default: $GITHUB_WORKSPACE, else the current folder)",
    )
    output_dir: Optional[str] = Field(
        None,
        alias="FATHOM_OUTPUT_DIR",
        description="where report.md, result.json and claude.log go (default: $RUNNER_TEMP/fathom)",
    )
    runner_temp: str = Field(
        "/tmp",
        alias="RUNNER_TEMP",
        description="the runner's temporary folder",
    )

    @property
    def out(
        self,
    ) -> str:
        """The run's output folder: output_dir, or fathom/ in the runner's temporary folder."""
        return self.output_dir or self.runner_temp.rstrip("/") + "/fathom"


class HeatmapSettings(BaseModel):
    """The heat map's inputs: the atlas folder, the agent's leveling, the risk model and its overrides, the coverage."""

    model_config = GROUP

    atlas: str = Field(
        ATLAS_FOLDER,
        alias="FATHOM_ATLAS",
        description="the atlas folder, in the workspace: the only place fathom writes",
    )
    use_claude: bool = Field(
        False,
        alias="FATHOM_USE_CLAUDE",
        description="let the agent level the four aspects",
    )
    coverage_report: Optional[str] = Field(
        None,
        alias="FATHOM_COVERAGE_REPORT",
        description="the coverage report (coverage.xml or a Go coverprofile), relative to the workspace (default: found)",
    )
    include: str = Field(
        "",
        alias="FATHOM_INCLUDE",
        description="globs of the only source paths rated, one per line (instead of the risk model's)",
    )
    exclude: str = Field(
        "",
        alias="FATHOM_EXCLUDE",
        description="globs of source paths left out, one per line (added to the risk model's)",
    )
    risk_model: Optional[str] = Field(
        None,
        alias="FATHOM_RISK_MODEL",
        description="the risk-model file, relative to the workspace (default: .fathom/risk-model.json when present)",
    )
    depth: Optional[int] = Field(
        None,
        ge=1,
        alias="FATHOM_DEPTH",
        description="levels of modules, 1 being the top-level folders (instead of the risk model's)",
    )
    max_modules: Optional[int] = Field(
        None,
        ge=1,
        alias="FATHOM_MAX_MODULES",
        description="at most this many modules (instead of the risk model's)",
    )


class AgentSettings(BaseModel):
    """The CI agent: its model and turn limit, the Claude Code to install, and what to add to its prompt."""

    model_config = GROUP

    model: Optional[str] = Field(
        None,
        alias="FATHOM_CLAUDE_MODEL",
        description="the agent's model (default: Claude Code's)",
    )
    max_turns: int = Field(
        MAX_TURNS,
        ge=1,
        alias="FATHOM_MAX_TURNS",
        description="the agent's turn limit",
    )
    claude_code_version: str = Field(
        CLAUDE_CODE_VERSION,
        alias="FATHOM_CLAUDE_VERSION",
        description="the Claude Code to install when claude is missing",
    )
    extra_prompt: str = Field(
        "",
        alias="FATHOM_EXTRA_PROMPT",
        description="added to the agent's prompt",
    )


class GitHubSettings(BaseModel):
    """What GitHub Actions sets: the step's outputs and job-summary files, and that this is its runner."""

    model_config = GROUP

    step_outputs: str = Field(
        "/dev/null",
        alias="GITHUB_OUTPUT",
        description="the step-outputs file",
    )
    step_summary: str = Field(
        "/dev/null",
        alias="GITHUB_STEP_SUMMARY",
        description="the job-summary file",
    )
    in_actions: bool = Field(
        False,
        alias="GITHUB_ACTIONS",
        description="set on a GitHub Actions runner",
    )


class CredentialSettings(BaseModel):
    """Claude's ways to sign in besides federation; fathom checks that exactly one is set."""

    model_config = GROUP

    api_key: Optional[SecretStr] = Field(
        None,
        alias="ANTHROPIC_API_KEY",
        description="an Anthropic API key",
    )
    auth_token: Optional[SecretStr] = Field(
        None,
        alias="ANTHROPIC_AUTH_TOKEN",
        description="a bearer token for the API (in place of a key)",
    )
    oauth_token: Optional[SecretStr] = Field(
        None,
        alias="CLAUDE_CODE_OAUTH_TOKEN",
        description="a Claude Code OAuth token",
    )
    bedrock: bool = Field(
        False,
        alias="CLAUDE_CODE_USE_BEDROCK",
        description="Claude on Amazon Bedrock",
    )
    vertex: bool = Field(
        False,
        alias="CLAUDE_CODE_USE_VERTEX",
        description="Claude on Google Vertex AI",
    )

    @property
    def sign_ins(
        self,
    ) -> list[str]:
        """The variables of the ways to sign in that are set."""
        return [str(field.alias) for name, field in type(self).model_fields.items() if getattr(self, name)]


class FederationSettings(BaseModel):
    """Keyless sign-in by workload identity federation, and the job's means to request its OIDC token."""

    model_config = GROUP

    rule_id: Optional[str] = Field(
        None,
        alias="ANTHROPIC_FEDERATION_RULE_ID",
        description="keyless: the workload identity federation rule the job's OIDC token is traded under",
    )
    organization_id: Optional[str] = Field(
        None,
        alias="ANTHROPIC_ORGANIZATION_ID",
        description="keyless: the Anthropic organization",
    )
    service_account_id: Optional[str] = Field(
        None,
        alias="ANTHROPIC_SERVICE_ACCOUNT_ID",
        description="keyless: the service account to act as",
    )
    workspace_id: Optional[str] = Field(
        None,
        alias="ANTHROPIC_WORKSPACE_ID",
        description="keyless: the workspace, when the rule covers several",
    )
    token_request_url: Optional[str] = Field(
        None,
        alias="ACTIONS_ID_TOKEN_REQUEST_URL",
        description="with `id-token: write`: where the job requests its OIDC token",
    )
    token_request_token: Optional[SecretStr] = Field(
        None,
        alias="ACTIONS_ID_TOKEN_REQUEST_TOKEN",
        description="with `id-token: write`: the request's bearer token",
    )


class GroupedEnvironment(EnvSettingsSource):
    """The environment as {group: {variable: value}}, without empty variables, validated all at once."""

    def __call__(
        self,
    ) -> dict[str, dict[str, str]]:
        return {
            group: {name: value for name, value in self.env_vars.items() if name in names and value is not None}
            for group, names in Settings.group_variables().items()
        }


class Settings(BaseSettings):
    """A run's settings, in groups, each read from its own variable; an empty variable counts as unset."""

    model_config = SettingsConfigDict(
        frozen=True,
        extra="ignore",
        case_sensitive=True,
        env_ignore_empty=True,
    )

    run: RunSettings = RunSettings()
    heatmap: HeatmapSettings = HeatmapSettings()
    agent: AgentSettings = AgentSettings()
    github: GitHubSettings = GitHubSettings()
    credentials: CredentialSettings = CredentialSettings()
    federation: FederationSettings = FederationSettings()

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """The environment only: in CI a .env file or secrets folder would come from the rated checkout."""
        return (
            init_settings,
            GroupedEnvironment(
                settings_cls,
            ),
        )

    @classmethod
    def fields(
        cls,
    ) -> dict[str, FieldInfo]:
        """Every setting, by its dotted name (`heatmap.readme`), group by group."""
        found = {}
        for group, info in cls.model_fields.items():
            model = info.annotation
            if isinstance(model, type) and issubclass(model, BaseModel):
                found.update({"%s.%s" % (group, name): field for name, field in model.model_fields.items()})
        return found

    @classmethod
    def variables(
        cls,
        setting: str,
    ) -> list[str]:
        """The variables a dotted setting is read from, in order: the first one set wins."""
        field = cls.fields()[setting]
        if isinstance(field.validation_alias, AliasChoices):
            return [str(choice) for choice in field.validation_alias.choices]
        return [str(field.alias)]

    @classmethod
    def group_variables(
        cls,
    ) -> dict[str, set[str]]:
        """The variables each group's settings are read from, by group."""
        found: dict[str, set[str]] = {group: set() for group in cls.model_fields}
        for setting in cls.fields():
            found[setting.split(".")[0]].update(cls.variables(setting))
        return found
