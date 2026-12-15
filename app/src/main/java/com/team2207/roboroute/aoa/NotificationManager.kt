package com.team2207.roboroute.aoa

import com.team2207.roboroute.ui.home.NotificationLevel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import java.util.UUID

data class ActiveNotification(
    val id: String = UUID.randomUUID().toString(),
    val title: String,
    val description: String,
    val level: NotificationLevel,
    val durationMs: Long,
)

object NotificationManager {
    private val _current = MutableStateFlow<List<ActiveNotification>>(emptyList())
    val current: StateFlow<List<ActiveNotification>> = _current.asStateFlow()

    fun postNotification(
        title: String,
        description: String,
        level: NotificationLevel,
        durationMs: Long,
    ) {
        val newNotification =
            ActiveNotification(
                title = title,
                description = description,
                level = level,
                durationMs = durationMs,
            )
        // Appends new notifications to the existing list
        _current.update { currentList -> listOf(newNotification) + currentList }
    }

    // Pass the ID so you only dismiss the specific notification clicked
    fun dismiss(id: String) {
        _current.update { currentList -> currentList.filterNot { it.id == id } }
    }
}
