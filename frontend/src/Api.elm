module Api exposing (checkCore, deploy, diff, preview, publish, push, status)

import Http
import Json.Decode as Decode
import Json.Encode as Encode
import Types exposing (..)
import Url


changeDecoder : Decode.Decoder Change
changeDecoder =
    Decode.map2 Change
        (Decode.field "status" Decode.string)
        (Decode.field "path" Decode.string)


changesDecoder : Decode.Decoder (List Change)
changesDecoder =
    Decode.field "changes" (Decode.list changeDecoder)


gitStateDecoder : Decode.Decoder GitState
gitStateDecoder =
    Decode.field "kind" Decode.string
        |> Decode.andThen
            (\kind ->
                case kind of
                    "clean" ->
                        Decode.map Clean (Decode.field "branch" Decode.string)

                    "untracked-only" ->
                        Decode.map2 UntrackedOnly
                            (Decode.field "branch" Decode.string)
                            changesDecoder

                    "only-additions" ->
                        Decode.map2 OnlyAdditions
                            (Decode.field "branch" Decode.string)
                            changesDecoder

                    "only-deletions" ->
                        Decode.map2 OnlyDeletions
                            (Decode.field "branch" Decode.string)
                            changesDecoder

                    "contains-updates" ->
                        Decode.map2 ContainsUpdates
                            (Decode.field "branch" Decode.string)
                            changesDecoder

                    "diverged" ->
                        Decode.map3 Diverged
                            (Decode.field "branch" Decode.string)
                            (Decode.field "ahead" Decode.int)
                            (Decode.field "behind" Decode.int)

                    "behind-origin" ->
                        Decode.map2 BehindOrigin
                            (Decode.field "branch" Decode.string)
                            (Decode.field "behind" Decode.int)

                    "ahead-of-origin" ->
                        Decode.map2 AheadOfOrigin
                            (Decode.field "branch" Decode.string)
                            (Decode.field "ahead" Decode.int)

                    "fetch-failed" ->
                        Decode.map FetchFailed (Decode.field "reason" Decode.string)

                    "auth-error" ->
                        Decode.map AuthError (Decode.field "reason" Decode.string)

                    "status-failed" ->
                        Decode.map StatusFailed (Decode.field "reason" Decode.string)

                    _ ->
                        Decode.fail ("unknown git state: " ++ kind)
            )


gateDecoder : Decode.Decoder GateVerdict
gateDecoder =
    Decode.field "kind" Decode.string
        |> Decode.andThen
            (\kind ->
                case kind of
                    "gate-pass" ->
                        Decode.succeed GatePass

                    "gate-blocked" ->
                        Decode.map2 GateBlocked
                            (Decode.field "reason" Decode.string)
                            (Decode.field "state" gitStateDecoder)

                    _ ->
                        Decode.fail ("unknown gate verdict: " ++ kind)
            )


statusViewDecoder : Decode.Decoder StatusView
statusViewDecoder =
    Decode.map2 StatusView
        (Decode.field "state" gitStateDecoder)
        (Decode.field "gate" gateDecoder)


publishFileDecoder : Decode.Decoder PublishFile
publishFileDecoder =
    Decode.map2 PublishFile
        (Decode.field "status" Decode.string)
        (Decode.field "path" Decode.string)


previewReadyDecoder : Decode.Decoder PreviewReadyData
previewReadyDecoder =
    Decode.map5 PreviewReadyData
        (Decode.field "branch" Decode.string)
        (Decode.field "ahead" Decode.int)
        (Decode.field "behind" Decode.int)
        (Decode.field "files" (Decode.list publishFileDecoder))
        (Decode.field "preview_id" Decode.string)


publishPreviewDecoder : Decode.Decoder PublishPreview
publishPreviewDecoder =
    Decode.field "kind" Decode.string
        |> Decode.andThen
            (\kind ->
                case kind of
                    "publish-preview-ready" ->
                        Decode.map PreviewReady previewReadyDecoder

                    "publish-preview-blocked" ->
                        Decode.map PreviewBlocked (Decode.field "reason" Decode.string)

                    _ ->
                        Decode.fail ("unknown publish preview: " ++ kind)
            )


publishDiffDecoder : Decode.Decoder PublishDiff
publishDiffDecoder =
    Decode.field "kind" Decode.string
        |> Decode.andThen
            (\kind ->
                case kind of
                    "publish-diff-text" ->
                        Decode.map2 DiffText
                            (Decode.field "path" Decode.string)
                            (Decode.field "diff" Decode.string)

                    "publish-diff-binary" ->
                        Decode.map DiffBinary (Decode.field "path" Decode.string)

                    "publish-diff-failed" ->
                        Decode.map DiffFailed (Decode.field "reason" Decode.string)

                    _ ->
                        Decode.fail ("unknown publish diff: " ++ kind)
            )


publishOutcomeDecoder : Decode.Decoder PublishOutcome
publishOutcomeDecoder =
    Decode.field "kind" Decode.string
        |> Decode.andThen
            (\kind ->
                case kind of
                    "publish-request-invalid" ->
                        Decode.map PublishInvalid (Decode.field "reason" Decode.string)

                    "publish-blocked" ->
                        Decode.map PublishBlocked (Decode.field "reason" Decode.string)

                    "publish-stale" ->
                        Decode.map PublishStale (Decode.field "reason" Decode.string)

                    "publish-stage-failed" ->
                        Decode.map PublishStageFailed (Decode.field "reason" Decode.string)

                    "publish-commit-failed" ->
                        Decode.map PublishCommitFailed (Decode.field "reason" Decode.string)

                    "publish-commit-read-failed" ->
                        Decode.map PublishCommitReadFailed (Decode.field "reason" Decode.string)

                    "publish-push-failed" ->
                        Decode.map2 PublishPushFailed
                            (Decode.field "commit" Decode.string)
                            (Decode.field "reason" Decode.string)

                    "publish-succeeded" ->
                        Decode.map3
                            (\branch commit pushed ->
                                PublishSucceeded
                                    { branch = branch
                                    , commit = commit
                                    , pushed = pushed
                                    }
                            )
                            (Decode.field "branch" Decode.string)
                            (Decode.field "commit" Decode.string)
                            (Decode.field "pushed" Decode.int)

                    _ ->
                        Decode.fail ("unknown publish outcome: " ++ kind)
            )


pushOutcomeDecoder : Decode.Decoder PushOutcome
pushOutcomeDecoder =
    Decode.field "kind" Decode.string
        |> Decode.andThen
            (\kind ->
                case kind of
                    "push-succeeded" ->
                        Decode.map2 PushSucceeded
                            (Decode.field "branch" Decode.string)
                            (Decode.field "pushed" Decode.int)

                    "push-blocked" ->
                        Decode.map PushBlocked (Decode.field "reason" Decode.string)

                    "push-failed" ->
                        Decode.map PushFailed (Decode.field "reason" Decode.string)

                    "push-nothing" ->
                        Decode.map PushNothing (Decode.field "branch" Decode.string)

                    _ ->
                        Decode.fail ("unknown push outcome: " ++ kind)
            )


coreCheckDecoder : Decode.Decoder CoreCheckOutcome
coreCheckDecoder =
    Decode.field "kind" Decode.string
        |> Decode.andThen
            (\kind ->
                case kind of
                    "core-check-passed" ->
                        Decode.succeed CoreCheckPassed

                    "core-check-failed" ->
                        Decode.map CoreCheckFailed (Decode.field "reason" Decode.string)

                    _ ->
                        Decode.fail ("unknown core check result: " ++ kind)
            )


coreStartDecoder : Decode.Decoder CoreStartResult
coreStartDecoder =
    Decode.field "kind" Decode.string
        |> Decode.andThen
            (\kind ->
                case kind of
                    "core-started" ->
                        Decode.succeed CoreStarted

                    "core-start-failed" ->
                        Decode.map CoreStartFailed (Decode.field "reason" Decode.string)

                    _ ->
                        Decode.fail ("unknown core start result: " ++ kind)
            )


deployOutcomeDecoder : Decode.Decoder DeployOutcome
deployOutcomeDecoder =
    Decode.field "kind" Decode.string
        |> Decode.andThen
            (\kind ->
                case kind of
                    "deploy-succeeded" ->
                        Decode.map2
                            (\output backup ->
                                DeploySucceeded
                                    { output = output
                                    , backup = backup
                                    }
                            )
                            (Decode.field "output" Decode.string)
                            (Decode.field "backup" Decode.string)

                    "blocked-before-backup" ->
                        Decode.map2 BlockedBeforeBackup
                            (Decode.field "reason" Decode.string)
                            (Decode.field "state" gitStateDecoder)

                    "blocked-by-backup" ->
                        Decode.map BlockedByBackup (Decode.field "reason" Decode.string)

                    "blocked-by-stop" ->
                        Decode.map2 BlockedByStop
                            (Decode.field "reason" Decode.string)
                            (Decode.field "backup" Decode.string)

                    "blocked-after-stop" ->
                        Decode.map4 BlockedAfterStop
                            (Decode.field "reason" Decode.string)
                            (Decode.field "state" gitStateDecoder)
                            (Decode.field "backup" Decode.string)
                            (Decode.field "restart" coreStartDecoder)

                    "blocked-by-pull" ->
                        Decode.map4 BlockedByPull
                            (Decode.field "reason" Decode.string)
                            (Decode.field "output" Decode.string)
                            (Decode.field "backup" Decode.string)
                            (Decode.field "restart" coreStartDecoder)

                    "blocked-by-verify" ->
                        Decode.map5 BlockedByVerify
                            (Decode.field "reason" Decode.string)
                            (Decode.field "output" Decode.string)
                            (Decode.field "modified" (Decode.list Decode.string))
                            (Decode.field "backup" Decode.string)
                            (Decode.field "restart" coreStartDecoder)

                    "blocked-by-start" ->
                        Decode.map3 BlockedByStart
                            (Decode.field "reason" Decode.string)
                            (Decode.field "output" Decode.string)
                            (Decode.field "backup" Decode.string)

                    _ ->
                        Decode.fail ("unknown deploy outcome: " ++ kind)
            )


status : (Result Http.Error StatusView -> msg) -> Cmd msg
status toMsg =
    Http.get
        { url = "status"
        , expect = Http.expectJson toMsg statusViewDecoder
        }


preview : (Result Http.Error PublishPreview -> msg) -> Cmd msg
preview toMsg =
    Http.get
        { url = "publish/preview"
        , expect = Http.expectJson toMsg publishPreviewDecoder
        }


diff : String -> (Result Http.Error PublishDiff -> msg) -> Cmd msg
diff path toMsg =
    Http.get
        { url = "publish/diff?path=" ++ Url.percentEncode path
        , expect = Http.expectJson toMsg publishDiffDecoder
        }


publish : List String -> String -> String -> (Result Http.Error PublishOutcome -> msg) -> Cmd msg
publish paths message previewId toMsg =
    Http.post
        { url = "publish"
        , body =
            Http.jsonBody
                (Encode.object
                    [ ( "paths", Encode.list Encode.string paths )
                    , ( "message", Encode.string message )
                    , ( "preview_id", Encode.string previewId )
                    ]
                )
        , expect = Http.expectJson toMsg publishOutcomeDecoder
        }


push : (Result Http.Error PushOutcome -> msg) -> Cmd msg
push toMsg =
    Http.post
        { url = "publish/push"
        , body = Http.emptyBody
        , expect = Http.expectJson toMsg pushOutcomeDecoder
        }


checkCore : (Result Http.Error CoreCheckOutcome -> msg) -> Cmd msg
checkCore toMsg =
    Http.post
        { url = "core/check"
        , body = Http.emptyBody
        , expect = Http.expectJson toMsg coreCheckDecoder
        }


deploy : (Result Http.Error DeployOutcome -> msg) -> Cmd msg
deploy toMsg =
    Http.post
        { url = "deploy"
        , body = Http.emptyBody
        , expect = Http.expectJson toMsg deployOutcomeDecoder
        }
