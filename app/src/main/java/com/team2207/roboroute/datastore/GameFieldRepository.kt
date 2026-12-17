package com.team2207.roboroute.datastore

import android.content.Context
import androidx.datastore.core.DataStore
import androidx.datastore.dataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.catch
import java.io.IOException

val Context.gameFieldDataStore: DataStore<GameField> by dataStore(
    fileName = "game_field.pb",
    serializer = GameFieldSerializer,
)

class GameFieldRepository(
    private val context: Context,
) {
    val gameFieldFlow: Flow<GameField> =
        context.gameFieldDataStore.data
            .catch { exception ->
                if (exception is IOException) {
                    emit(GameFieldSerializer.defaultValue)
                } else {
                    throw exception
                }
            }

    suspend fun updateGameField(
        game: String,
        width: Double,
        height: Double,
        isCenterOrigin: Boolean = false,
    ) {
        context.gameFieldDataStore.updateData { current ->
            current
                .toBuilder()
                .setGame(game)
                .setWidth(width)
                .setHeight(height)
                .setIsCenterOrigin(isCenterOrigin)
                .build()
        }
    }

    suspend fun updateGame(game: String) {
        context.gameFieldDataStore.updateData { current ->
            current
                .toBuilder()
                .setGame(game)
                .build()
        }
    }

    suspend fun updateDimensions(
        width: Double,
        height: Double,
    ) {
        context.gameFieldDataStore.updateData { current ->
            current
                .toBuilder()
                .setWidth(width)
                .setHeight(height)
                .build()
        }
    }

    suspend fun replaceAll(gameField: GameField) {
        context.gameFieldDataStore.updateData { gameField }
    }
}
