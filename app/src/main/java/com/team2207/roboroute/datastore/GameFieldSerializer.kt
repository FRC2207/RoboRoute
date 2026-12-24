package com.team2207.roboroute.datastore

import androidx.datastore.core.CorruptionException
import androidx.datastore.core.Serializer
import com.google.protobuf.InvalidProtocolBufferException
import java.io.InputStream
import java.io.OutputStream

object GameFieldSerializer : Serializer<GameField> {
    override val defaultValue: GameField =
        GameField
            .newBuilder()
            .setGame("2026")
            .setWidth(16.54175)
            .setHeight(8.0137)
            .setIsCenterOrigin(false)
            .build()

    override suspend fun readFrom(input: InputStream): GameField {
        try {
            return GameField.parseFrom(input)
        } catch (exception: InvalidProtocolBufferException) {
            throw CorruptionException("Cannot read proto.", exception)
        }
    }

    override suspend fun writeTo(
        t: GameField,
        output: OutputStream,
    ) {
        t.writeTo(output)
    }
}
