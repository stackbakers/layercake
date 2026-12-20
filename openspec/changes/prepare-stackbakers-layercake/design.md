# Design

## Context

The public GitLab source serves release tags. The requested GitHub repository is not yet publicly accessible.

## Goals / Non-Goals

Use StackBakers as the organization and Layercake as the product. Keep internal identifiers stable.

## Decisions

Show `stackbakers/layercake` as the intended GitHub mirror. Keep a working upstream clone command and direct contributions to GitLab. Retain independent verification of trusted release commits for review tools.

## Risks / Trade-offs

A mirror may be missing or lag behind upstream. Explain how to obtain releases from GitLab and avoid implying publication or ownership of an unverified repository.
