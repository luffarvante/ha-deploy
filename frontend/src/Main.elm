module Main exposing (main)

import Api
import Browser
import Http
import Set
import Types exposing (..)
import View exposing (Busy(..), DiffState(..), Loadable(..), Model, Msg(..), initModel, view)


main : Program () Model Msg
main =
    Browser.element
        { init = init
        , update = update
        , subscriptions = \_ -> Sub.none
        , view = view
        }


init : () -> ( Model, Cmd Msg )
init _ =
    ( initModel
    , refreshCommands
    )


refreshCommands : Cmd Msg
refreshCommands =
    Cmd.batch
        [ Api.status StatusLoaded
        , Api.preview PreviewLoaded
        ]


update : Msg -> Model -> ( Model, Cmd Msg )
update msg model =
    case msg of
        RefreshAll ->
            ( { model
                | status = Loading
                , preview = Loading
                , selected = Set.empty
                , diff = Nothing
                , busy = BusyRefresh
                , previewStale = False
                , deployError = Nothing
                , publishError = Nothing
                , pushError = Nothing
                , publishResult = Nothing
                , pushResult = Nothing
              }
            , refreshCommands
            )

        RefreshPreview ->
            ( { model
                | preview = Loading
                , selected = Set.empty
                , diff = Nothing
                , busy = BusyRefresh
                , previewStale = False
                , publishError = Nothing
                , pushError = Nothing
                , publishResult = Nothing
                , pushResult = Nothing
              }
            , Api.preview PreviewLoaded
            )

        StatusLoaded result ->
            let
                updated =
                    case result of
                        Ok statusView ->
                            { model | status = Loaded statusView }

                        Err err ->
                            { model | status = LoadFailed (errorToString err) }
            in
            ( { updated | busy = settleBusy updated }, Cmd.none )

        PreviewLoaded result ->
            let
                updated =
                    case result of
                        Ok previewValue ->
                            { model
                                | preview = Loaded previewValue
                                , selected = Set.empty
                                , diff = Nothing
                                , previewStale = False
                            }

                        Err err ->
                            { model | preview = LoadFailed (errorToString err) }
            in
            ( { updated | busy = settleBusy updated }, Cmd.none )

        DiffLoaded result ->
            case result of
                Ok diff ->
                    ( { model | diff = Just (DiffReady diff) }, Cmd.none )

                Err err ->
                    ( { model
                        | diff = Just (DiffReady (DiffFailed (errorToString err)))
                      }
                    , Cmd.none
                    )

        LoadDiff path ->
            ( { model | diff = Just (DiffLoading path) }
            , Api.diff path DiffLoaded
            )

        CloseDiff ->
            ( { model | diff = Nothing }, Cmd.none )

        ToggleFile path checked ->
            ( { model
                | selected =
                    if checked then
                        Set.insert path model.selected

                    else
                        Set.remove path model.selected
              }
            , Cmd.none
            )

        SelectAll ->
            case model.preview of
                Loaded (PreviewReady data) ->
                    ( { model | selected = Set.fromList (List.map .path data.files) }
                    , Cmd.none
                    )

                _ ->
                    ( model, Cmd.none )

        SelectNone ->
            ( { model | selected = Set.empty }, Cmd.none )

        SetMessage message ->
            ( { model | message = message }, Cmd.none )

        DeployClicked ->
            ( { model
                | busy = BusyDeploy
                , deployError = Nothing
                , deployResult = Nothing
              }
            , Api.deploy DeployFinished
            )

        DeployFinished result ->
            case result of
                Ok outcome ->
                    refreshAfterMutation
                        { model
                            | busy = Idle
                            , deployResult = Just outcome
                            , checkResult = Nothing
                            , checkError = Nothing
                        }

                Err err ->
                    ( { model
                        | busy = Idle
                        , deployError = Just (errorToString err)
                      }
                    , Cmd.none
                    )

        PublishClicked ->
            case model.preview of
                Loaded (PreviewReady data) ->
                    if canPublish model then
                        ( { model
                            | busy = BusyPublish
                            , publishError = Nothing
                            , publishResult = Nothing
                            , pushError = Nothing
                            , pushResult = Nothing
                          }
                        , Api.publish
                            (Set.toList model.selected)
                            (String.trim model.message)
                            data.previewId
                            PublishFinished
                        )

                    else
                        ( model, Cmd.none )

                _ ->
                    ( model, Cmd.none )

        PublishFinished result ->
            case result of
                Ok outcome ->
                    publishFinished outcome model

                Err err ->
                    ( { model
                        | busy = Idle
                        , publishError = Just (errorToString err)
                      }
                    , Cmd.none
                    )

        PushClicked ->
            ( { model
                | busy = BusyPush
                , pushError = Nothing
                , pushResult = Nothing
              }
            , Api.push PushFinished
            )

        PushFinished result ->
            case result of
                Ok outcome ->
                    case outcome of
                        PushSucceeded _ _ ->
                            refreshAfterMutation
                                { model
                                    | busy = Idle
                                    , pushResult = Just outcome
                                    , publishResult = Nothing
                                }

                        PushNothing _ ->
                            refreshAfterMutation
                                { model
                                    | busy = Idle
                                    , pushResult = Just outcome
                                    , publishResult = Nothing
                                }

                        _ ->
                            refreshAfterMutation
                                { model
                                    | busy = Idle
                                    , pushResult = Just outcome
                                }

                Err err ->
                    ( { model
                        | busy = Idle
                        , pushError = Just (errorToString err)
                      }
                    , Cmd.none
                    )

        CheckClicked ->
            ( { model
                | busy = BusyCheck
                , checkError = Nothing
                , checkResult = Nothing
              }
            , Api.checkCore CheckFinished
            )

        CheckFinished result ->
            case result of
                Ok outcome ->
                    ( { model | busy = Idle, checkResult = Just outcome }, Cmd.none )

                Err err ->
                    ( { model
                        | busy = Idle
                        , checkError = Just (errorToString err)
                      }
                    , Cmd.none
                    )


settleBusy : Model -> Busy
settleBusy model =
    if model.busy == BusyRefresh && not (isLoading model.status) && not (isLoading model.preview) then
        Idle

    else
        model.busy


isLoading : Loadable a -> Bool
isLoading loadable =
    case loadable of
        Loading ->
            True

        _ ->
            False


errorToString : Http.Error -> String
errorToString err =
    case err of
        Http.BadUrl url ->
            "bad URL: " ++ url

        Http.Timeout ->
            "request timed out"

        Http.NetworkError ->
            "network error"

        Http.BadStatus code ->
            "server answered HTTP " ++ String.fromInt code

        Http.BadBody body ->
            "unexpected response: " ++ body


canPublish : Model -> Bool
canPublish model =
    model.busy
        == Idle
        && not model.previewStale
        && not (Set.isEmpty model.selected)
        && not (String.isEmpty (String.trim model.message))


publishFinished : PublishOutcome -> Model -> ( Model, Cmd Msg )
publishFinished outcome model =
    let
        updated =
            { model
                | busy = Idle
                , publishResult = Just outcome
            }
    in
    case outcome of
        PublishStale _ ->
            ( { updated | previewStale = True }, Cmd.none )

        PublishSucceeded _ ->
            refreshAfterMutation { updated | selected = Set.empty, diff = Nothing }

        PublishPushFailed _ _ ->
            refreshAfterMutation { updated | selected = Set.empty, diff = Nothing }

        PublishStageFailed _ ->
            refreshAfterMutation { updated | diff = Nothing }

        PublishCommitFailed _ ->
            refreshAfterMutation { updated | diff = Nothing }

        PublishCommitReadFailed _ ->
            refreshAfterMutation { updated | diff = Nothing }

        PublishBlocked _ ->
            ( updated, Cmd.none )

        PublishInvalid _ ->
            ( updated, Cmd.none )


refreshAfterMutation : Model -> ( Model, Cmd Msg )
refreshAfterMutation model =
    ( { model
        | status = Loading
        , preview = Loading
        , selected = Set.empty
        , diff = Nothing
        , previewStale = False
      }
    , refreshCommands
    )
