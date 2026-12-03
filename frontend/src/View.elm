module View exposing
    ( Busy(..)
    , DiffState(..)
    , Loadable(..)
    , Model
    , Msg(..)
    , initModel
    , view
    )

import Html exposing (..)
import Html.Attributes exposing (..)
import Html.Events exposing (onCheck, onClick, onInput)
import Http
import Set exposing (Set)
import Types exposing (..)


type Loadable a
    = Loading
    | Loaded a
    | LoadFailed String


type Busy
    = Idle
    | BusyRefresh
    | BusyCheck
    | BusyDeploy
    | BusyPublish
    | BusyPush


type DiffState
    = DiffLoading String
    | DiffReady PublishDiff


type alias Model =
    { status : Loadable StatusView
    , preview : Loadable PublishPreview
    , selected : Set String
    , diff : Maybe DiffState
    , message : String
    , busy : Busy
    , previewStale : Bool
    , deployResult : Maybe DeployOutcome
    , publishResult : Maybe PublishOutcome
    , pushResult : Maybe PushOutcome
    , deployError : Maybe String
    , publishError : Maybe String
    , pushError : Maybe String
    , checkResult : Maybe CoreCheckOutcome
    , checkError : Maybe String
    }


type Msg
    = StatusLoaded (Result Http.Error StatusView)
    | PreviewLoaded (Result Http.Error PublishPreview)
    | DiffLoaded (Result Http.Error PublishDiff)
    | RefreshAll
    | RefreshPreview
    | LoadDiff String
    | CloseDiff
    | ToggleFile String Bool
    | SelectAll
    | SelectNone
    | SetMessage String
    | DeployClicked
    | DeployFinished (Result Http.Error DeployOutcome)
    | PublishClicked
    | PublishFinished (Result Http.Error PublishOutcome)
    | PushClicked
    | PushFinished (Result Http.Error PushOutcome)
    | CheckClicked
    | CheckFinished (Result Http.Error CoreCheckOutcome)


initModel : Model
initModel =
    { status = Loading
    , preview = Loading
    , selected = Set.empty
    , diff = Nothing
    , message = "Update Home Assistant config"
    , busy = BusyRefresh
    , previewStale = False
    , deployResult = Nothing
    , publishResult = Nothing
    , pushResult = Nothing
    , deployError = Nothing
    , publishError = Nothing
    , pushError = Nothing
    , checkResult = Nothing
    , checkError = Nothing
    }


view : Model -> Html Msg
view model =
    div [ class "app" ]
        [ header [ class "app-header" ]
            [ h1 [] [ text "HA Deploy" ]
            , p [ class "muted" ]
                [ text "Check the configuration, commit and push local changes, or pull from Git and restart Home Assistant." ]
            ]
        , statusPanel model
        , publishPanel model
        , checkPanel model
        , deployPanel model
        ]


panelHeader : String -> Html Msg -> Html Msg
panelHeader title action =
    div [ class "panel-header" ]
        [ h2 [] [ text title ]
        , action
        ]


panelDescription : String -> Html Msg
panelDescription description =
    p [ class "panel-description" ] [ text description ]


errorBox : String -> Html Msg
errorBox message =
    div [ class "message error" ] [ text message ]


warningBox : String -> Html Msg
warningBox message =
    div [ class "message warning" ] [ text message ]


successBox : String -> Html Msg
successBox message =
    div [ class "message success" ] [ text message ]


outputBox : String -> Html Msg
outputBox output =
    if String.isEmpty (String.trim output) then
        text ""

    else
        pre [ class "output" ] [ text output ]


statusPanel : Model -> Html Msg
statusPanel model =
    section [ class "panel" ]
        [ panelHeader "Status"
            (button
                [ onClick RefreshAll, disabled (model.busy /= Idle) ]
                [ text "Refresh" ]
            )
        , panelDescription "Git state and whether a pull is allowed."
        , case model.status of
            Loading ->
                p [ class "muted" ] [ text "Checking status..." ]

            LoadFailed err ->
                errorBox ("Status request failed: " ++ err)

            Loaded statusView ->
                div []
                    [ p [] [ text (describeGitState statusView.state) ]
                    , gateView statusView.gate
                    , changesView statusView.state
                    ]
        ]


gateView : GateVerdict -> Html Msg
gateView gate =
    case gate of
        GatePass ->
            p [ class "message success" ] [ text "Pull & restart is allowed." ]

        GateBlocked reason _ ->
            errorBox ("Pull & restart blocked: " ++ reason)


changesView : GitState -> Html Msg
changesView state =
    let
        changes =
            changesOf state
    in
    if List.isEmpty changes then
        text ""

    else
        ul [ class "change-list" ]
            (List.map
                (\change ->
                    li []
                        [ code [ class "status" ] [ text change.status ]
                        , text " "
                        , code [] [ text change.path ]
                        ]
                )
                changes
            )


describeGitState : GitState -> String
describeGitState state =
    case state of
        Clean branch ->
            "Clean on " ++ branch

        UntrackedOnly branch changes ->
            "On " ++ branch ++ " — " ++ countLabel (List.length changes) "untracked file" "untracked files"

        OnlyAdditions branch changes ->
            "On " ++ branch ++ " — " ++ countLabel (List.length changes) "addition" "additions"

        OnlyDeletions branch changes ->
            "On " ++ branch ++ " — " ++ countLabel (List.length changes) "deletion" "deletions"

        ContainsUpdates branch changes ->
            "On " ++ branch ++ " — " ++ countLabel (List.length changes) "changed file" "changed files"

        Diverged branch ahead behind ->
            "On " ++ branch ++ " — diverged (ahead " ++ String.fromInt ahead ++ ", behind " ++ String.fromInt behind ++ ")"

        BehindOrigin branch behind ->
            "On " ++ branch ++ " — behind origin by " ++ String.fromInt behind

        AheadOfOrigin branch ahead ->
            "On " ++ branch ++ " — ahead of origin by " ++ String.fromInt ahead

        FetchFailed reason ->
            "Fetch failed: " ++ reason

        AuthError reason ->
            "Authentication failed: " ++ reason

        StatusFailed reason ->
            "Status failed: " ++ reason


changesOf : GitState -> List Change
changesOf state =
    case state of
        UntrackedOnly _ changes ->
            changes

        OnlyAdditions _ changes ->
            changes

        OnlyDeletions _ changes ->
            changes

        ContainsUpdates _ changes ->
            changes

        _ ->
            []


countLabel : Int -> String -> String -> String
countLabel count singular plural =
    String.fromInt count
        ++ " "
        ++ (if count == 1 then
                singular

            else
                plural
           )


publishPanel : Model -> Html Msg
publishPanel model =
    section [ class "panel" ]
        [ panelHeader "Commit & push"
            (button
                [ onClick RefreshPreview, disabled (model.busy /= Idle) ]
                [ text "Refresh preview" ]
            )
        , panelDescription "Select changed files, review their diffs, commit, and push to Git."
        , case model.preview of
            Loading ->
                p [ class "muted" ] [ text "Loading changes..." ]

            LoadFailed err ->
                errorBox ("Preview request failed: " ++ err)

            Loaded (PreviewBlocked reason) ->
                errorBox ("Commit & push blocked: " ++ reason)

            Loaded (PreviewReady data) ->
                previewView model data
        , publishOutcomeView model
        , pushOutcomeView model
        , diffView model
        ]


previewView : Model -> PreviewReadyData -> Html Msg
previewView model data =
    let
        selectedCount =
            Set.size model.selected
    in
    div []
        [ p [] [ text ("Branch: " ++ data.branch) ]
        , if data.ahead > 0 then
            p [ class "message warning" ]
                [ text
                    (countLabel data.ahead "existing commit" "existing commits"
                        ++ " will also be pushed."
                    )
                ]

          else
            text ""
        , if model.previewStale then
            warningBox "This preview is stale. Refresh and review before publishing."

          else
            text ""
        , if List.isEmpty data.files then
            p [ class "muted" ] [ text "No changes to commit." ]

          else
            div []
                [ div [ class "row" ]
                    [ button
                        [ onClick SelectAll, disabled (model.busy /= Idle) ]
                        [ text "Select all" ]
                    , button
                        [ onClick SelectNone, disabled (model.busy /= Idle) ]
                        [ text "Select none" ]
                    , span [ class "muted" ]
                        [ text (String.fromInt selectedCount ++ " selected") ]
                    ]
                , fileTable model data.files
                , label [ class "field" ]
                    [ span [] [ text "Commit message" ]
                    , textarea
                        [ value model.message
                        , onInput SetMessage
                        , rows 3
                        , disabled (model.busy /= Idle)
                        ]
                        []
                    ]
                , button
                    [ class "primary"
                    , onClick PublishClicked
                    , disabled (not (canPublish model))
                    ]
                    [ text
                        (if model.busy == BusyPublish then
                            "Committing and pushing..."

                         else
                            "Commit & push selected"
                        )
                    ]
                ]
        , if data.ahead > 0 then
            div [ class "row" ]
                [ button
                    [ onClick PushClicked, disabled (not (canPush model data)) ]
                    [ text
                        (if model.busy == BusyPush then
                            "Pushing..."

                         else
                            "Push existing commits"
                        )
                    ]
                ]

          else
            text ""
        ]


fileTable : Model -> List PublishFile -> Html Msg
fileTable model files =
    table [ class "files" ]
        [ thead []
            [ tr []
                [ th [] [ text "" ]
                , th [] [ text "Status" ]
                , th [] [ text "Path" ]
                ]
            ]
        , tbody []
            (List.map (fileRow model) files)
        ]


fileRow : Model -> PublishFile -> Html Msg
fileRow model file =
    let
        selected =
            Set.member file.path model.selected
    in
    tr [ classList [ ( "selected", selected ) ] ]
        [ td []
            [ input
                [ type_ "checkbox"
                , checked selected
                , onCheck (ToggleFile file.path)
                , disabled (model.busy /= Idle)
                ]
                []
            ]
        , td [] [ code [ class "status" ] [ text file.status ] ]
        , td []
            [ button
                [ class "link"
                , onClick (LoadDiff file.path)
                , disabled (model.busy /= Idle)
                ]
                [ text file.path ]
            ]
        ]


canPublish : Model -> Bool
canPublish model =
    model.busy
        == Idle
        && not model.previewStale
        && not (Set.isEmpty model.selected)
        && not (String.isEmpty (String.trim model.message))


canPush : Model -> PreviewReadyData -> Bool
canPush model data =
    model.busy == Idle && not model.previewStale && data.ahead > 0


publishOutcomeView : Model -> Html Msg
publishOutcomeView model =
    case model.publishError of
        Just err ->
            errorBox ("Commit & push request failed: " ++ err)

        Nothing ->
            case model.publishResult of
                Nothing ->
                    text ""

                Just outcome ->
                    publishOutcomeViewFor model.busy outcome


publishOutcomeViewFor : Busy -> PublishOutcome -> Html Msg
publishOutcomeViewFor busy outcome =
    case outcome of
        PublishInvalid reason ->
            errorBox ("Commit & push request invalid: " ++ reason)

        PublishBlocked reason ->
            errorBox ("Commit & push blocked: " ++ reason)

        PublishStale reason ->
            div []
                [ warningBox ("Preview is stale: " ++ reason)
                , button
                    [ onClick RefreshAll, disabled (busy /= Idle) ]
                    [ text "Refresh" ]
                ]

        PublishStageFailed reason ->
            errorBox ("Could not stage selected files: " ++ reason)

        PublishCommitFailed reason ->
            errorBox ("Commit failed: " ++ reason ++ " (selected changes may remain staged)")

        PublishCommitReadFailed reason ->
            errorBox ("Commit succeeded but HEAD could not be read: " ++ reason)

        PublishPushFailed commit reason ->
            div []
                [ errorBox
                    ("Push failed for commit "
                        ++ String.left 12 commit
                        ++ ": "
                        ++ reason
                    )
                , button
                    [ onClick PushClicked, disabled (busy /= Idle) ]
                    [ text "Retry push" ]
                ]

        PublishSucceeded data ->
            successBox
                ("Committed and pushed "
                    ++ String.left 12 data.commit
                    ++ " on "
                    ++ data.branch
                    ++ " ("
                    ++ countLabel data.pushed "commit" "commits"
                    ++ " pushed)."
                )


pushOutcomeView : Model -> Html Msg
pushOutcomeView model =
    case model.pushError of
        Just err ->
            errorBox ("Push request failed: " ++ err)

        Nothing ->
            case model.pushResult of
                Nothing ->
                    text ""

                Just outcome ->
                    case outcome of
                        PushSucceeded branch pushed ->
                            successBox
                                ("Pushed "
                                    ++ countLabel pushed "commit" "commits"
                                    ++ " on "
                                    ++ branch
                                    ++ "."
                                )

                        PushBlocked reason ->
                            errorBox ("Push blocked: " ++ reason)

                        PushFailed reason ->
                            errorBox ("Push failed: " ++ reason)

                        PushNothing branch ->
                            p [ class "muted" ]
                                [ text ("No unpushed commits on " ++ branch ++ ".") ]


checkPanel : Model -> Html Msg
checkPanel model =
    section [ class "panel" ]
        [ panelHeader "Check config"
            (button
                [ onClick CheckClicked, disabled (model.busy /= Idle) ]
                [ text
                    (if model.busy == BusyCheck then
                        "Checking..."

                     else
                        "Run config check"
                    )
                ]
            )
        , panelDescription "Runs Home Assistant's configuration check without restarting anything."
        , case model.checkError of
            Just err ->
                errorBox ("Config check request failed: " ++ err)

            Nothing ->
                case model.checkResult of
                    Nothing ->
                        text ""

                    Just outcome ->
                        checkOutcomeView outcome
        ]


checkOutcomeView : CoreCheckOutcome -> Html Msg
checkOutcomeView outcome =
    case outcome of
        CoreCheckPassed ->
            successBox "Configuration is valid."

        CoreCheckFailed reason ->
            div []
                [ errorBox "Configuration check failed."
                , outputBox reason
                ]


deployPanel : Model -> Html Msg
deployPanel model =
    section [ class "panel" ]
        [ panelHeader "Pull & restart"
            (button
                [ class "primary"
                , onClick DeployClicked
                , disabled (not (canDeploy model))
                ]
                [ text
                    (if model.busy == BusyDeploy then
                        "Pulling and restarting..."

                     else
                        "Pull & restart"
                    )
                ]
            )
        , panelDescription "Back up config, stop Home Assistant, pull from Git, verify, and start again."
        , case model.deployError of
            Just err ->
                errorBox ("Pull & restart request failed: " ++ err)

            Nothing ->
                case model.deployResult of
                    Nothing ->
                        text ""

                    Just outcome ->
                        deployOutcomeView outcome
        ]


canDeploy : Model -> Bool
canDeploy model =
    model.busy
        == Idle
        && (case model.status of
                Loaded statusView ->
                    case statusView.gate of
                        GatePass ->
                            True

                        GateBlocked _ _ ->
                            False

                Loading ->
                    False

                LoadFailed _ ->
                    False
           )


deployOutcomeView : DeployOutcome -> Html Msg
deployOutcomeView outcome =
    case outcome of
        DeploySucceeded data ->
            div []
                [ successBox ("Pull & restart succeeded. Backup: " ++ data.backup)
                , outputBox data.output
                ]

        BlockedBeforeBackup reason state ->
            div []
                [ errorBox ("Pull & restart blocked before backup: " ++ reason)
                , p [] [ text (describeGitState state) ]
                ]

        BlockedByBackup reason ->
            errorBox ("Backup failed: " ++ reason)

        BlockedByStop reason backup ->
            errorBox ("Core stop failed: " ++ reason ++ " (backup " ++ backup ++ ")")

        BlockedAfterStop reason state backup restart ->
            div []
                [ errorBox ("Pull & restart blocked after stop: " ++ reason)
                , p [] [ text (describeGitState state) ]
                , p [ class "muted" ] [ text ("Backup: " ++ backup) ]
                , p [] [ text (restartText restart) ]
                ]

        BlockedByPull reason output backup restart ->
            div []
                [ errorBox ("Pull failed: " ++ reason)
                , p [ class "muted" ] [ text ("Backup: " ++ backup) ]
                , p [] [ text (restartText restart) ]
                , outputBox output
                ]

        BlockedByVerify reason output modified backup restart ->
            div []
                [ errorBox ("Verify failed: " ++ reason)
                , p [ class "muted" ] [ text ("Backup: " ++ backup) ]
                , p [] [ text (restartText restart) ]
                , ul [] (List.map (\entry -> li [] [ code [] [ text entry ] ]) modified)
                , outputBox output
                ]

        BlockedByStart reason output backup ->
            div []
                [ errorBox ("Core start failed: " ++ reason)
                , p [ class "muted" ] [ text ("Backup: " ++ backup) ]
                , outputBox output
                ]


restartText : CoreStartResult -> String
restartText restart =
    case restart of
        CoreStarted ->
            "Core was restarted."

        CoreStartFailed reason ->
            "Core restart failed: " ++ reason


diffView : Model -> Html Msg
diffView model =
    case model.diff of
        Nothing ->
            text ""

        Just (DiffLoading path) ->
            div [ class "diff" ]
                [ panelHeader ("Diff: " ++ path)
                    (button [ onClick CloseDiff ] [ text "Close" ])
                , p [ class "muted" ] [ text "Loading diff..." ]
                ]

        Just (DiffReady diff) ->
            let
                path =
                    case diff of
                        DiffText filePath _ ->
                            filePath

                        DiffBinary filePath ->
                            filePath

                        DiffFailed _ ->
                            "Diff"
            in
            div [ class "diff" ]
                [ panelHeader ("Diff: " ++ path)
                    (button [ onClick CloseDiff ] [ text "Close" ])
                , case diff of
                    DiffText _ diffText ->
                        if String.isEmpty diffText then
                            p [ class "muted" ] [ text "No textual changes." ]

                        else
                            pre [ class "diff-body" ] [ text diffText ]

                    DiffBinary _ ->
                        p [ class "muted" ] [ text "Binary file; no textual diff." ]

                    DiffFailed reason ->
                        errorBox reason
                ]
