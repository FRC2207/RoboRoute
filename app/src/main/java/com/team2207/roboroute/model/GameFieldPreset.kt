package com.team2207.roboroute.model

data class GameFieldPreset(
    val name: String,
    val widthMeters: Double,
    val heightMeters: Double,
    val isCenterOrigin: Boolean = false,
)

val GAME_PRESETS =
    listOf(
        GameFieldPreset(name = "2024", widthMeters = 17.55, heightMeters = 8.05, isCenterOrigin = false),
        GameFieldPreset(name = "2025", widthMeters = 16.54175, heightMeters = 8.211, isCenterOrigin = false),
        GameFieldPreset(name = "2026", widthMeters = 16.54175, heightMeters = 8.0137, isCenterOrigin = false),
        GameFieldPreset(name = "2027", widthMeters = 17.50000, heightMeters = 8.5000, isCenterOrigin = true),
        GameFieldPreset(name = "evergreen", widthMeters = 16.54175, heightMeters = 8.0137, isCenterOrigin = false),
    )
