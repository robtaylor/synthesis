// Case statements, loops, functions, and incomplete claims that must not be trusted.
module control (
    input  logic [2:0]  op,
    input  logic [7:0]  a, b,
    input  logic [31:0] w,
    output logic [7:0]  full, partial, priority_case, casez_, unique_, looped,
    output logic [3:0]  first,
    output logic        found
);
    function automatic logic [7:0] rotate(input logic [7:0] x, input logic [2:0] n);
        rotate = (x << n) | (x >> (8 - n));
    endfunction
    always_comb begin
        case (op)
            3'd0: full = a;
            3'd1: full = b;
            3'd2: full = a + b;
            3'd3: full = a - b;
            3'd4: full = a & b;
            3'd5: full = a | b;
            3'd6: full = rotate(a, b[2:0]);
            3'd7: full = 8'd0;
        endcase
    end
    always_comb begin
        partial = b;
        case (op)
            3'd1, 3'd5: partial = a;
            3'd2: partial[3:0] = a[7:4];
            default: ;
        endcase
    end
    always_comb begin
        if (op[0]) priority_case = a;
        else if (op[1]) priority_case = b;
        else if (op[2]) priority_case = a ^ b;
        else priority_case = '0;
    end
    always_comb begin
        casez (op)
            3'b1??: casez_ = a;
            3'b01?: casez_ = b;
            default: casez_ = 8'h11;
        endcase
    end
    always_comb begin
        unique_ = a;
        unique case (op)
            3'd1: unique_ = b;
            3'd2: unique_ = 8'd3;
        endcase
    end
    always_comb begin
        looped = '0;
        for (int i = 0; i < 4; i++) looped = looped + w[8*i +: 8];
    end
    always_comb begin
        found = 0;
        first = 0;
        for (int i = 0; i < 8; i++)
            if (!found && a[i]) begin
                found = 1;
                first = i[3:0];
            end
    end
endmodule
